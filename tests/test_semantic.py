"""Phase 4.1: the semantic layer compiles governed metrics into bound, read-only SQL.

Each test pins one promise: definitions are complete, numbers match hand-written
computations, filters can't shift a metric's meaning, bad input is rejected, injection is
bound as data, "coming soon" is honest, and every result carries a receipt.
"""

from __future__ import annotations

from datetime import date

import duckdb
import numpy as np
import pandas as pd
import pytest

from kaizen.pipeline import LakePaths
from kaizen.semantic import ComingSoonError, InvalidRequestError, catalog, query_metric
from kaizen.semantic._model import load_model

AS_OF = date(2022, 6, 30)


@pytest.fixture
def gold(built_lake):
    return LakePaths(built_lake).gold


@pytest.fixture(scope="module")
def rich_gold(tmp_path_factory):
    """258 products with real flags and price spread: the small fixture has only 3 products
    per category, which made some comparisons vacuous (0 rows == 0 rows)."""
    from kaizen.anomaly import write_attack_scenario
    from kaizen.pipeline import PipelineConfig, run_pipeline

    root = tmp_path_factory.mktemp("semantic_rich")
    write_attack_scenario(root / "source", n_clean=240, n_per_attack=6, seed=7)
    run_pipeline(root / "source", root / "lake", replay_until=date(2023, 9, 30), config=PipelineConfig(per_category_limit=1000))
    return LakePaths(root / "lake").gold


def _reviews(gold) -> pd.DataFrame:
    return duckdb.sql(f"""
        SELECT r.*, p.category, p.is_flagged FROM '{gold}/fact_review.parquet' r
        JOIN '{gold}/dim_product.parquet' p USING (product_id)
    """).df()


def test_every_active_metric_has_a_template_and_required_fields():
    model = load_model()
    required = {"name", "decision", "description", "formula", "grain", "unit", "min_n", "caveat", "synonyms", "status"}
    for m in model.metrics.values():
        assert required <= set(m.raw), m.name
        assert m.status in {"active", "coming_soon"}
        assert m.template_path.exists() == (m.status == "active"), m.name


def test_catalog_lists_metrics_filters_and_coming_soon():
    cat = catalog()
    names = {m["name"] for m in cat["metrics"]}
    assert {"momentum", "bayesian_rating", "price_percentile_in_category", "price_changes"} <= names
    soon = next(m for m in cat["metrics"] if m["name"] == "price_changes")
    assert soon["status"] == "coming_soon"
    assert "category" in cat["filters"] and cat["filters"]["category"]["type"] == "enum"


def _controlled_gold(path, counts):
    """Gold with exact review counts per product: {pid: (reviews in prev 90d, in last 90d, first_review_days_ago)}."""
    rows, products = [], []
    as_of = pd.Timestamp(AS_OF)
    for pid, (prev, recent, first_ago) in counts.items():
        products.append({"product_id": pid, "product_name": f"Product {pid}", "brand": "B", "category": "Headphones & Audio",
                         "price": 50.0, "price_tier": "mid", "is_flagged": False, "rating_number": prev + recent})
        days = [first_ago] + [170 - i for i in range(max(prev - 1, 0))] + [80 - (i % 80) for i in range(recent)]
        days = days[: prev + recent] if prev + recent else []
        for i, d in enumerate(days):
            rows.append({"review_id": f"{pid}-{i}", "product_id": pid, "user_id": f"u{i}", "rating": 4.0, "verified": True,
                         "review_ts": as_of - pd.Timedelta(days=d, hours=1), "is_clean": True, "is_synthetic": False})
    path.mkdir(parents=True)
    con = duckdb.connect()
    for name, df in (("fact_review", pd.DataFrame(rows)), ("dim_product", pd.DataFrame(products))):
        con.register("t", df)
        con.execute(f"COPY t TO '{path / name}.parquet' (FORMAT parquet)")
        con.unregister("t")
    return path


def test_momentum_matches_hand_computation_and_skips_launches(tmp_path):
    # pid: (previous 90d, last 90d, days since first review)
    gold = _controlled_gold(tmp_path / "g", {"GROW": (12, 36, 170), "FLAT": (15, 15, 170), "LAUNCH": (0, 223, 60)})
    rows = {r["product_id"]: r for r in query_metric(gold, "momentum", as_of=AS_OF, top_n=50).rows}
    assert set(rows) == {"GROW", "FLAT"}, "launch must not appear as momentum"
    assert rows["GROW"]["value"] == pytest.approx(np.log1p(36) - np.log1p(12))
    assert rows["FLAT"]["value"] == pytest.approx(0.0)
    launches = {r["product_id"] for r in query_metric(gold, "new_launches", as_of=AS_OF, top_n=50).rows}
    assert launches == {"LAUNCH"}


def test_bayesian_prior_does_not_move_when_filtering(gold):
    full = {r["product_id"]: r["value"] for r in query_metric(gold, "bayesian_rating", as_of=AS_OF, top_n=50).rows}
    audio = query_metric(gold, "bayesian_rating", filters={"category": "Headphones & Audio"}, as_of=AS_OF, top_n=50)
    assert len(audio.rows) >= 2 and all(r["category"] == "Headphones & Audio" for r in audio.rows)
    for row in audio.rows:
        assert row["value"] == pytest.approx(full[row["product_id"]])


def test_percentile_is_ranked_before_filtering(rich_gold):
    def pct(filters):
        rows = query_metric(rich_gold, "price_percentile_in_category", filters=filters, top_n=50, order="asc").rows
        return {r["product_id"]: r for r in rows}

    full = {}
    for cat in ("Headphones & Audio", "Laptops & Accessories", "Smart Home & Wearables", "Tablets & E-readers"):
        full |= pct({"category": cat})
    cheap = query_metric(rich_gold, "price_percentile_in_category", filters={"price_max": 200}, top_n=50).rows
    assert len(cheap) >= 10, "vacuous: too few rows compared"
    assert all(r["price"] <= 200 for r in cheap)
    checked = 0
    for row in cheap:                       # same percentile with or without the price filter
        if row["product_id"] in full:
            assert row["value"] == pytest.approx(full[row["product_id"]]["value"])
            checked += 1
    assert checked >= 10, "vacuous: too few products cross-checked"


def test_anomaly_flag_rate_counts_flagged_products(rich_gold):
    gold = rich_gold
    result = query_metric(gold, "anomaly_flag_rate", as_of=AS_OF)
    assert len(result.rows) == 4, "vacuous: expected all four categories"
    assert any(r["value"] > 0 for r in result.rows), "vacuous: no flagged products"
    products = duckdb.sql(f"SELECT category, is_flagged FROM '{gold}/dim_product.parquet' WHERE category <> 'UNKNOWN'").df()
    expected = products.groupby("category")["is_flagged"].mean()
    counts = products.groupby("category").size()
    for row in result.rows:
        assert row["value"] == pytest.approx(expected[row["category"]])
    assert {r["category"] for r in result.rows} == set(counts[counts >= 10].index)


@pytest.mark.parametrize(
    ("metric", "filters", "top_n"),
    [
        ("not_a_metric", None, 5),
        ("momentum", {"colour": "red"}, 5),                    # unknown filter
        ("momentum", {"category": "Cameras"}, 5),              # value outside the enum
        ("momentum", {"price_max": "cheap"}, 5),               # wrong type
        ("anomaly_flag_rate", {"brand": "Sony"}, 5),           # product filter on a category-grain metric
        ("momentum", None, 500),                               # over the row limit
    ],
)
def test_bad_requests_are_rejected_not_guessed(gold, metric, filters, top_n):
    with pytest.raises(InvalidRequestError):
        query_metric(gold, metric, filters=filters, as_of=AS_OF, top_n=top_n)


def test_injection_attempt_is_bound_as_data(gold):
    evil = "x' OR 1=1; DROP TABLE gold.dim_product; --"
    result = query_metric(gold, "avg_rating", filters={"brand": evil}, as_of=AS_OF)
    assert result.rows == []
    assert evil not in result.receipt["sql"]                    # the value never enters the SQL text
    assert query_metric(gold, "avg_rating", as_of=AS_OF).rows   # tables untouched


def test_coming_soon_metric_is_honest(gold):
    with pytest.raises(ComingSoonError, match="price history"):
        query_metric(gold, "price_changes", as_of=AS_OF)


def test_small_samples_are_suppressed_and_counted(gold):
    result = query_metric(gold, "rating_trend", as_of=AS_OF, top_n=50)
    assert all(r["n"] >= 5 for r in result.rows)
    assert result.receipt["suppressed_below_min_n"] >= 0


def test_receipt_is_complete_and_stable(gold):
    a = query_metric(gold, "bayesian_rating", filters={"price_tier": "premium"}, as_of=AS_OF, top_n=3)
    b = query_metric(gold, "bayesian_rating", filters={"price_tier": "premium"}, as_of=AS_OF, top_n=3)
    for key in ("metric", "definition_version", "as_of", "filters", "row_count", "sql", "params", "digest", "unit"):
        assert key in a.receipt
    assert a.receipt["digest"] == b.receipt["digest"]
    assert a.receipt["params"]["prior_weight"] == 20


def test_momentum_is_displayed_as_percent_growth(tmp_path):
    gold = _controlled_gold(tmp_path / "g", {"GROW": (12, 36, 170)})
    row = query_metric(gold, "momentum", as_of=AS_OF, top_n=1).rows[0]
    assert row["display"] == f"{np.expm1(row['value']) * 100:+.0f}%"
