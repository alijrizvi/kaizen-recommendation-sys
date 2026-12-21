"""Seasonal legitimacy check (slice 3.5): Negative Binomial surge labels + chi-squared GoF.

Labels and thresholds come from SPEC INV-09 / INV-11. A tiny Gold lake is written directly,
with products whose weekly demand has a known story.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from kaizen.demand import assess_surges, seasonal_shape_test
from kaizen.spec import invariant_params

FIRST_WEEK = date(2020, 1, 6)       # a Monday
TARGET_WEEK = date(2022, 11, 21)    # a Monday in Q4, after two prior Q4s (2020, 2021)


def _weeks(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        out.append(d)
        d += timedelta(days=7)
    return out


def _write_gold(gold: Path, stories: dict[str, dict]) -> None:
    rng = np.random.default_rng(3)
    reviews, products, flags = [], [], []
    for pid, story in stories.items():
        products.append({"product_id": pid, "category": story["category"], "is_flagged": story.get("flag", False)})
        if story.get("flag"):
            flags.append({"product_id": pid, "reason": "suspicious_low_price", "score": 0.1, "flagged_on": None})
        for week in _weeks(story.get("start", FIRST_WEEK), date(2023, 9, 25)):
            n_clean, n_unclean = story["weekly"](week, rng)
            for i in range(n_clean + n_unclean):
                ts = datetime.combine(week, datetime.min.time()) + timedelta(hours=float(rng.uniform(0, 160)))
                reviews.append({"product_id": pid, "review_ts": ts, "is_clean": i < n_clean, "is_synthetic": False})
    gold.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    for name, rows in (("fact_review", reviews), ("dim_product", products), ("fact_anomaly_flag", flags)):
        df = pd.DataFrame(rows) if rows else pd.DataFrame(
            {"product_id": pd.Series(dtype=str), "reason": pd.Series(dtype=str),
             "score": pd.Series(dtype=float), "flagged_on": pd.Series(dtype="datetime64[us]")})
        con.register("t", df)
        con.execute(f"COPY t TO '{gold / name}.parquet' (FORMAT parquet)")
        con.unregister("t")


def _q4_peak(week: date, rng) -> tuple[int, int]:
    return int(rng.poisson(15 if week.month in (10, 11, 12) else 5)), 0


def _flat_then(spike_clean: int, spike_unclean: int):
    def weekly(week: date, rng) -> tuple[int, int]:
        if week == TARGET_WEEK:
            return spike_clean, spike_unclean
        return int(rng.poisson(5)), 0
    return weekly


def _shifted_peak(week: date, rng) -> tuple[int, int]:
    """Q4 peak until 2022, then the peak moves to spring in 2023."""
    if week.year < 2023:
        return _q4_peak(week, rng)
    return int(rng.poisson(15 if week.month in (3, 4, 5) else 5)), 0


@pytest.fixture(scope="module")
def gold(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("demand") / "gold"
    _write_gold(path, {
        "HOLIDAY": {"category": "Stable", "weekly": _q4_peak},
        "STABLE2": {"category": "Stable", "weekly": _q4_peak},
        "SPIKE": {"category": "Flat", "weekly": _flat_then(60, 0)},
        "FAKE": {"category": "Flat", "weekly": _flat_then(10, 50)},
        "FLAGGED": {"category": "Flat", "weekly": _flat_then(60, 0), "flag": True},
        "NEWBIE": {"category": "Flat", "weekly": _flat_then(60, 0), "start": date(2022, 3, 7)},
        "SHIFTED": {"category": "Shifted", "weekly": _shifted_peak},
        "BLIP": {"category": "Flat", "weekly": lambda w, rng: (1 if w == TARGET_WEEK else int(rng.random() < 0.02), 0)},
        "QUIET": {"category": "Quiet", "weekly": lambda w, rng: (int(rng.poisson(1)), 0)},
        "TINY": {"category": "Tiny", "weekly": lambda w, rng: (int(w.month == 6 and w.day <= 7), 0)},
    })
    return path


@pytest.fixture(scope="module")
def labels(gold) -> dict[str, str]:
    df = assess_surges(gold, TARGET_WEEK)
    return dict(zip(df["product_id"], df["label"]))


def test_a_holiday_surge_that_matches_past_seasons_is_normal(labels):
    assert labels["HOLIDAY"] == "normal"


def test_a_clean_surge_above_the_band_is_unusual_not_spurious(labels):
    assert labels["SPIKE"] == "unusual"


def test_a_surge_with_flagged_reviews_is_spurious(labels):
    assert labels["FAKE"] == "spurious"


def test_a_product_level_flag_makes_a_surge_spurious(labels):
    assert labels["FLAGGED"] == "spurious"


def test_a_blip_below_the_volume_floor_is_never_a_surge(gold):
    """INV-09 min_observed_reviews: going from ~0 to 1 review is noise, not a surge."""
    row = assess_surges(gold, TARGET_WEEK).set_index("product_id").loc["BLIP"]
    assert row["label"] == "normal" and row["reason"] == "below_min_volume"


def test_low_volume_products_still_get_a_label(labels):
    """Regression: Poisson-like data drives the NB dispersion to zero and the fit fails;
    the Poisson fallback must still give a verdict."""
    assert labels["QUIET"] in {"normal", "unusual"}


def test_too_little_history_gives_no_label(labels):
    """INV-09: NEWBIE has only one prior Q4 (2022 is the target), so no verdict."""
    assert labels["NEWBIE"] == "not_enough_history"


def test_surge_output_has_the_prediction_band(gold):
    df = assess_surges(gold, TARGET_WEEK).set_index("product_id")
    row = df.loc["SPIKE"]
    assert row["observed"] == 60 and row["expected"] < row["upper_bound"] < 60
    assert df.loc["HOLIDAY", "expected"] > 10  # the model learned the Q4 season


def test_week_must_start_on_monday(gold):
    with pytest.raises(ValueError):
        assess_surges(gold, date(2022, 11, 22))


def test_gof_same_seasonal_shape_has_small_effect(gold):
    result = seasonal_shape_test(gold, 2022, category="Stable")
    assert result["valid"], result
    assert result["cohens_w"] < 0.2  # small effect: only sampling noise differs
    json.dumps(result)


def test_gof_detects_a_changed_seasonal_shape(gold):
    result = seasonal_shape_test(gold, 2023, category="Shifted")
    assert result["valid"], result
    assert result["significant"] and result["cohens_w"] > 0.3
    assert result["p_value"] < invariant_params("INV-11")["alpha"]


def test_gof_is_suppressed_when_expected_counts_are_too_small(gold):
    result = seasonal_shape_test(gold, 2022, category="Tiny")
    assert not result["valid"]
    assert result["reason"] in {"expected_count_below_minimum", "not_enough_history"}
