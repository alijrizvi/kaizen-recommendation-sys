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


def test_knn_scores_only_the_requested_users():
    """Regression: scoring every training user needs an (n_users x n_items) dense matrix,
    which hung the real-data run. Only the users being evaluated may be scored."""
    import pandas as pd

    from kaizen.recsys._eval import _knn_rankings

    train = pd.DataFrame(
        {
            "user_id": ["a", "a", "b", "b", "c", "c", "d"],
            "product_id": ["X", "Y", "X", "Z", "Y", "Z", "X"],
            "rating": [5.0, 5.0, 5.0, 4.0, 5.0, 2.0, 5.0],
        }
    )
    ranked = _knn_rankings(train, ["a", "d"], depth=3, batch=1)
    assert set(ranked) == {"a", "d"}
    # cos(X,Z) = 1/(sqrt3*sqrt1.25) ~ 0.52 > cos(X,Y) = 1/(sqrt3*sqrt2) ~ 0.41
    assert ranked["d"] == ["Z", "Y"]
    assert all(isinstance(p, str) for p in ranked["a"])
