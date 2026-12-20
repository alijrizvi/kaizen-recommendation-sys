"""Anomaly gate v2 (slice 3.4): Isolation Forest + chi-squared, validated on injected attacks.

The detection bar comes from SPEC INV-12 and the test rules from INV-11, never hard-coded here.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from kaizen.anomaly import burst_independence_test, evaluate_gate, write_attack_scenario
from kaizen.pipeline import LakePaths, PipelineConfig, run_pipeline
from kaizen.spec import invariant_params

SCENARIO_CONFIG = PipelineConfig(per_category_limit=1000)


@pytest.fixture(scope="module")
def scenario(tmp_path_factory) -> tuple[Path, dict[str, str]]:
    root = tmp_path_factory.mktemp("scenario")
    labels = write_attack_scenario(root / "source", n_clean=240, n_per_attack=6, seed=11)
    run_pipeline(root / "source", root / "lake", replay_until=date(2023, 9, 30), config=SCENARIO_CONFIG)
    return LakePaths(root / "lake").gold, labels


def test_scenario_has_three_attack_types_with_known_labels(scenario):
    _, labels = scenario
    assert set(labels.values()) == {"review_burst", "scam_price", "rating_drip"}
    assert sum(1 for v in labels.values() if v == "rating_drip") == 6


def test_silver_carries_is_synthetic_from_source(scenario, built_lake):
    """Only injected attacks are synthetic; the background stands in for real products."""
    gold, labels = scenario
    silver = gold.parent / "02_interim"
    synthetic = {r[0] for r in duckdb.sql(f"SELECT product_id FROM '{silver}/products.parquet' WHERE is_synthetic").fetchall()}
    assert synthetic == set(labels)
    assert duckdb.sql(
        f"SELECT bool_and(is_synthetic = NOT starts_with(product_id, 'SYNCLEAN')) "
        f"FROM '{silver}/reviews.parquet'"
    ).fetchall()[0][0]
    real = LakePaths(built_lake).silver
    assert not duckdb.sql(f"SELECT bool_or(is_synthetic) FROM '{real}/reviews.parquet'").fetchall()[0][0]


def test_forest_respects_its_flag_budget_on_real_rows(scenario):
    """SPEC INV-12 forest_flag_share: the forest may flag only a small share of real products."""
    gold, _ = scenario
    scores = gold.parent / "02_interim" / "anomaly_scores.parquet"
    share = duckdb.sql(f"SELECT avg(is_outlier::INT) FROM '{scores}' WHERE NOT is_synthetic").fetchall()[0][0]
    assert share <= invariant_params("INV-12")["forest_flag_share"] + 0.01


def test_isolation_forest_flags_reach_gold(scenario):
    gold, _ = scenario
    reasons = {r[0] for r in duckdb.sql(f"SELECT DISTINCT reason FROM '{gold}/fact_anomaly_flag.parquet'").fetchall()}
    assert "isolation_forest" in reasons


def test_products_with_too_few_reviews_are_not_scored(scenario):
    gold, _ = scenario
    scores = gold.parent / "02_interim" / "anomaly_scores.parquet"
    min_n = SCENARIO_CONFIG.iforest_min_reviews
    assert duckdb.sql(f"SELECT min(n_reviews) FROM '{scores}'").fetchall()[0][0] >= min_n


def test_gate_meets_the_inv12_detection_bar(scenario):
    gold, labels = scenario
    bar = invariant_params("INV-12")
    report = evaluate_gate(gold, labels)
    assert report["recall"] >= bar["min_recall_on_synthetic_attacks"], report
    assert report["false_positive_rate"] <= bar["max_false_positive_rate"], report
    assert report["passes_inv12"]


def test_isolation_forest_catches_what_the_rules_miss(scenario):
    """Slow 5-star drips never trip the burst or price rules; the forest must add value."""
    gold, labels = scenario
    report = evaluate_gate(gold, labels)
    assert report["recall_by_attack"]["rating_drip"] >= 0.5, report
    assert report["caught_only_by_isolation_forest"] > 0, report


def test_chi2_reports_effect_size_and_sample_size(scenario):
    gold, _ = scenario
    result = burst_independence_test(gold, burst_min_reviews=20, include_synthetic=True)
    assert result["valid"], result
    assert result["n"] > 0 and 0 < result["cramers_v"] <= 1
    assert result["p_value"] < invariant_params("INV-11")["alpha"]
    json.dumps(result)  # reports and the agent consume it as JSON (regression: numpy bools)


def test_chi2_is_suppressed_when_expected_counts_are_too_small(built_lake):
    """INV-11: the tiny fixture has one burst day, so an expected cell is below the minimum."""
    result = burst_independence_test(LakePaths(built_lake).gold, burst_min_reviews=20)
    assert not result["valid"]
    assert result["reason"] == "expected_count_below_minimum"
    assert result["min_expected"] < invariant_params("INV-11")["min_expected_cell_count"]
