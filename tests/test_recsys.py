"""Phase 3, slice 1: recommender baselines and their offline evaluation."""

from __future__ import annotations

from datetime import date

import pytest

from kaizen.pipeline import LakePaths
from kaizen.recsys import evaluate_models, ndcg_at_k, temporal_split

CUTOFF = date(2022, 1, 1)


def test_ndcg_is_one_for_perfect_ranking_and_zero_for_misses():
    assert ndcg_at_k(["a", "b"], {"a", "b"}, k=5) == pytest.approx(1.0)
    assert ndcg_at_k(["x", "y"], {"a"}, k=5) == 0.0
    assert 0 < ndcg_at_k(["x", "a"], {"a"}, k=5) < 1


def test_temporal_split_has_no_future_leakage(built_lake):
    train, test = temporal_split(LakePaths(built_lake).gold, CUTOFF)
    assert train["review_ts"].max().date() < CUTOFF <= test["review_ts"].min().date()


def test_split_excludes_dirty_and_flagged_rows(built_lake):
    train, test = temporal_split(LakePaths(built_lake).gold, CUTOFF)
    both = train.index.size + test.index.size
    assert both > 0
    assert train["is_clean"].all() and test["is_clean"].all()


def test_item_knn_beats_popularity_on_structured_fixture(built_lake):
    report = evaluate_models(LakePaths(built_lake).gold, CUTOFF, k=5)
    pop, knn = report["popularity"], report["item_knn"]
    assert report["n_eval_users"] > 0
    for model in (pop, knn):
        assert 0.0 <= model["ndcg@5"] <= 1.0 and 0.0 <= model["coverage"] <= 1.0
    assert knn["ndcg@5"] > pop["ndcg@5"]
