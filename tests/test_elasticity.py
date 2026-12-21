"""Slice 3.7: cross-sectional log-log price elasticity (SPEC INV-14), validated on a known answer."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from kaizen.demand import estimate_elasticity
from kaizen.spec import invariant_params

TRUE_ELASTICITY = -1.5
START, END = date(2022, 1, 1), date(2023, 1, 1)


def _gold(path: Path, n_products: int = 300, seed: int = 0, n_small: int = 10) -> Path:
    """Better products cost more AND sell more (the confounder). Demand responds to price
    with a known elasticity. Pre-window ratings reveal quality, as real reviews do."""
    rng = np.random.default_rng(seed)
    reviews, products = [], []
    t0 = datetime(2021, 1, 1)
    for i in range(n_products):
        quality = rng.normal()
        log_price = 5 + 0.5 * quality + rng.normal(0, 0.3)
        log_demand = 9.5 + TRUE_ELASTICITY * log_price + 1.0 * quality + rng.normal(0, 0.2)
        pid = f"P{i:03d}"
        products.append({"product_id": pid, "category": "Audio", "price": round(float(np.exp(log_price)), 2), "is_flagged": False})
        for _ in range(20):  # pre-window reviews: rating tracks quality
            rating = float(np.clip(np.round(3.5 + 0.6 * quality + rng.normal(0, 0.4)), 1, 5))
            reviews.append({"product_id": pid, "review_ts": t0 + timedelta(days=float(rng.uniform(0, 364))), "rating": rating})
        for _ in range(max(1, int(round(np.exp(log_demand))))):
            reviews.append({"product_id": pid, "review_ts": datetime(2022, 1, 1) + timedelta(days=float(rng.uniform(0, 364))), "rating": 4.0})
    for i in range(n_small):  # a category too small to report
        pid = f"S{i:02d}"
        products.append({"product_id": pid, "category": "Tiny", "price": 50.0 + i, "is_flagged": False})
        reviews.append({"product_id": pid, "review_ts": datetime(2022, 6, 1), "rating": 4.0})
    fr = pd.DataFrame(reviews).assign(is_clean=True, is_synthetic=False)
    path.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.register("r", fr)
    con.execute(f"COPY r TO '{path}/fact_review.parquet' (FORMAT parquet)")
    con.register("p", pd.DataFrame(products))
    con.execute(f"COPY p TO '{path}/dim_product.parquet' (FORMAT parquet)")
    return path


@pytest.fixture(scope="module")
def gold(tmp_path_factory) -> Path:
    return _gold(tmp_path_factory.mktemp("elasticity") / "gold")


def test_controls_remove_most_of_the_confounding_bias(tmp_path):
    """Across seeds, controls move the estimate from ~0 (naive) to near the truth.

    Honest limit, checked over 10 seeds: the rating is a *noisy* proxy for quality, so some
    bias remains (estimates cluster near -1.35, and the 95% CI covered -1.5 only 3/10
    times). The CI reflects sampling noise, not leftover confounding: report it as an
    association, which is why 3.8 adds causal methods.
    """
    controlled, naive = [], []
    for seed in range(5):
        gold = _gold(tmp_path / f"g{seed}", seed=seed)
        controlled.append(estimate_elasticity(gold, START, END)["categories"]["Audio"]["elasticity"])
        naive.append(estimate_elasticity(gold, START, END, controls=False)["categories"]["Audio"]["elasticity"])
    assert abs(np.mean(controlled) - TRUE_ELASTICITY) < 0.3, controlled
    assert abs(np.mean(naive) - TRUE_ELASTICITY) > 1.0, naive          # naive is badly wrong
    assert all(c < -1 for c in controlled)                             # always reads as "elastic"


def test_without_controls_the_confounder_hides_price_sensitivity(gold):
    """Why controls matter: better products cost more and sell more, so the naive slope
    understates how much demand falls with price (here it looks like zero)."""
    naive = estimate_elasticity(gold, START, END, controls=False)["categories"]["Audio"]
    assert naive["interpretation"] == "not_distinguishable_from_zero", naive


def test_small_categories_are_suppressed(gold):
    tiny = estimate_elasticity(gold, START, END)["categories"]["Tiny"]
    assert tiny["status"] == "insufficient_data"
    assert tiny["n"] < invariant_params("INV-14")["min_products_per_category"]
    assert "elasticity" not in tiny


def test_report_carries_uncertainty_and_is_json(gold):
    report = estimate_elasticity(gold, START, END)
    est = report["categories"]["Audio"]
    for key in ("elasticity", "ci_low", "ci_high", "p_value", "n", "r2", "interpretation"):
        assert key in est
    assert report["pooled"]["status"] == "ok"
    json.dumps(report)


def test_positive_slope_is_labelled_confounded():
    from kaizen.demand._elasticity import _interpret

    assert _interpret(0.4, 0.1, 0.7) == "confounded"
    assert _interpret(-0.6, -0.9, -0.3) == "inelastic"
    assert _interpret(-0.2, -0.8, 0.4) == "not_distinguishable_from_zero"
