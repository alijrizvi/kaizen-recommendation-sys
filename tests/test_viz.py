"""kaizen.viz: data prep runs anywhere; chart smoke tests run where Plotly is installed."""

from __future__ import annotations

from datetime import date

import pytest

from kaizen.pipeline import LakePaths
from kaizen.viz import data

AS_OF = date(2022, 6, 30)


def test_category_mix_covers_every_month_and_category(built_lake):
    mix = data.category_mix_monthly(LakePaths(built_lake).gold, date(2020, 1, 1), AS_OF)
    assert set(mix.columns) == {"month", "category", "reviews"}
    assert (mix["reviews"] > 0).all() and mix["category"].nunique() >= 3


def test_product_snapshot_uses_only_the_past_and_excludes_flagged(built_lake):
    gold = LakePaths(built_lake).gold
    snap = data.product_snapshot(gold, AS_OF)
    import duckdb
    flagged = {r[0] for r in duckdb.sql(f"SELECT product_id FROM '{gold}/dim_product.parquet' WHERE is_flagged").fetchall()}
    assert not flagged & set(snap["product_id"])
    assert (snap["reviews_90"] <= snap["reviews_365"]).all()
    early = data.product_snapshot(gold, date(2020, 6, 30))
    assert early["reviews_365"].sum() < snap["reviews_365"].sum()


def test_category_profile_is_scaled_zero_to_one(built_lake):
    prof = data.category_profile(LakePaths(built_lake).gold, AS_OF)
    assert prof["scaled"].between(0, 1).all()
    assert prof.groupby("metric")["scaled"].max().eq(1).all()


def test_anomaly_scores_join_categories(built_lake):
    paths = LakePaths(built_lake)
    scores = data.anomaly_scores(paths.silver, paths.gold)
    assert {"category", "anomaly_score", "is_flagged"} <= set(scores.columns)


def test_every_chart_builds(built_lake):
    pytest.importorskip("plotly")
    from kaizen.viz import charts

    paths = LakePaths(built_lake)
    snap = data.product_snapshot(paths.gold, AS_OF)
    figs = [
        charts.category_mix_area(data.category_mix_monthly(paths.gold, date(2020, 1, 1), AS_OF)),
        charts.price_ridgeline(snap),
        charts.loglog_price_demand(snap),
        charts.opportunity_quadrants(snap, min_reviews=1),
        charts.anomaly_beeswarm(data.anomaly_scores(paths.silver, paths.gold)),
        charts.category_radar(data.category_profile(paths.gold, AS_OF)),
        charts.ablation_circular(data.ablation_drops({"without_group": {
            "collaborative": {"ndcg": 0.05, "drop_pct": 10.0}, "price": {"ndcg": 0.055, "drop_pct": 2.0}}})),
        charts.product_space_3d(snap),
    ]
    assert all(len(f.data) > 0 for f in figs)
    assert all(f.layout.title.text for f in figs)


def test_charts_have_a_bounded_height(built_lake):
    """Readable but never overflowing: every chart sets an explicit height within limits."""
    pytest.importorskip("plotly")
    from kaizen.viz import charts

    snap = data.product_snapshot(LakePaths(built_lake).gold, AS_OF)
    for fig in (charts.price_ridgeline(snap), charts.loglog_price_demand(snap), charts.product_space_3d(snap)):
        assert 500 <= fig.layout.height <= 800
