"""Slice 3.6: calibrated Random Forest re-ranker ("best match %"), SPEC INV-10."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from kaizen.pipeline import LakePaths
from kaizen.recsys import evaluate_models
from kaizen.recsys._eval import clean_reviews
from kaizen.recsys._reranker import FEATURES, calibration_report, candidates, features, train_reranker
from kaizen.spec import invariant_params

CUTOFF = date(2022, 1, 1)


@pytest.fixture
def lake_data(built_lake):
    gold = LakePaths(built_lake).gold
    reviews, products = clean_reviews(gold)
    return gold, reviews, products


def test_candidates_are_unseen_and_capped(lake_data):
    _, reviews, _ = lake_data
    history = reviews[reviews["review_ts"] < pd.Timestamp(CUTOFF)]
    users = sorted(history["user_id"].unique())[:5]
    cands = candidates(history, users, n=4)
    seen = set(zip(history["user_id"], history["product_id"]))
    assert not any(pair in seen for pair in zip(cands["user_id"], cands["product_id"]))
    assert cands.groupby("user_id").size().max() <= 4
    assert (cands.groupby("user_id")["knn_rank"].min() == 1).all()


def test_features_use_only_the_past(lake_data):
    """INV-06: adding reviews after T must not change features computed at T."""
    _, reviews, products = lake_data
    t = pd.Timestamp(CUTOFF)
    history = reviews[reviews["review_ts"] < t]
    users = sorted(history["user_id"].unique())[:5]
    cands = candidates(history, users, n=4)
    before = features(reviews, products, cands, t)
    future = reviews.head(50).assign(review_ts=t + pd.Timedelta(days=30))
    after = features(pd.concat([reviews, future]), products, cands, t)
    pd.testing.assert_frame_equal(before[FEATURES], after[FEATURES])
    assert np.isfinite(before[FEATURES].to_numpy()).all()


def test_calibration_report_applies_inv10():
    limit = invariant_params("INV-10")["max_expected_calibration_error"]
    rng = np.random.default_rng(0)
    p = rng.uniform(0, 0.3, 5000)
    honest = calibration_report(p, rng.random(5000) < p)
    assert honest["ece"] <= limit and honest["show_percentage"]
    overconfident = calibration_report(np.full(5000, 0.9), rng.random(5000) < 0.1)
    assert overconfident["ece"] > limit and not overconfident["show_percentage"]
    assert overconfident["predicted_to_actual_ratio"] > 5
    for key in ("brier", "base_rate", "mean_predicted", "n", "predicted_to_actual_ratio"):
        assert key in honest


def test_reranker_trains_on_a_window_before_the_cutoff(lake_data):
    _, reviews, products = lake_data
    model = train_reranker(reviews, products, fit_time=pd.Timestamp(CUTOFF) - pd.Timedelta(days=90))
    assert model is not None
    assert model.fit_time + pd.Timedelta(days=90) <= pd.Timestamp(CUTOFF)  # labels end before the test starts


def test_evaluation_reports_the_reranker_next_to_the_baselines(built_lake):
    report = evaluate_models(LakePaths(built_lake).gold, CUTOFF, k=5)
    rf = report["rf_reranker"]
    assert 0.0 <= rf["ndcg@5"] <= 1.0 and 0.0 <= rf["coverage"] <= 1.0
    assert {"ece", "brier", "show_percentage"} <= set(rf["calibration"])
    assert "ndcg_lift_rf_vs_knn" in report


def test_feature_groups_cover_every_feature_exactly_once():
    from kaizen.recsys._reranker import FEATURE_GROUPS

    flat = [f for cols in FEATURE_GROUPS.values() for f in cols]
    assert sorted(flat) == sorted(FEATURES) and len(flat) == len(set(flat))


def test_ablation_reports_every_group(built_lake):
    from kaizen.recsys import ablation_study
    from kaizen.recsys._reranker import FEATURE_GROUPS

    report = ablation_study(LakePaths(built_lake).gold, CUTOFF, k=5)
    assert 0.0 <= report["full_ndcg"] <= 1.0
    assert set(report["without_group"]) == set(FEATURE_GROUPS)
    assert all(0.0 <= v["ndcg"] <= 1.0 for v in report["without_group"].values())
