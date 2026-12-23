"""Phase 4.3: batch-scored recommendations + the read-only `recommend` tool.

Promises: top-k per active user, never something they already reviewed, never a flagged
product, a % only when calibration passed (INV-10), versioned rows, a bounded cost, and a
tool that reads the table instantly with structured errors.
"""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from kaizen import tools
from kaizen.pipeline import LakePaths
from kaizen.recsys import score_users

AS_OF = date(2022, 6, 30)


@pytest.fixture
def scored(built_lake):
    gold = LakePaths(built_lake).gold
    report = score_users(gold, AS_OF, k=3, max_users=500)
    return gold, report


def _recs(gold):
    return duckdb.sql(f"SELECT * FROM '{gold}/fact_recommendation.parquet'").df()


def test_scoring_writes_top_k_per_user_with_versions(scored):
    gold, report = scored
    recs = _recs(gold)
    assert report["n_users"] > 0 and len(recs) > 0
    assert recs.groupby("user_id").size().max() <= 3
    assert recs.groupby("user_id")["rank"].min().eq(1).all()
    assert recs["model_version"].notna().all() and (recs["as_of"] == str(AS_OF)).all()


def test_never_recommends_seen_or_flagged_products(scored):
    gold, _ = scored
    recs = _recs(gold)
    seen = duckdb.sql(f"""
        SELECT user_id, product_id FROM '{gold}/fact_review.parquet' WHERE review_ts < TIMESTAMP '{AS_OF}'
    """).df()
    overlap = recs.merge(seen, on=["user_id", "product_id"])
    assert overlap.empty, "recommended something the user already reviewed"
    flagged = set(duckdb.sql(f"SELECT product_id FROM '{gold}/dim_product.parquet' WHERE is_flagged").df()["product_id"])
    assert not flagged & set(recs["product_id"])


def test_percentage_only_when_calibration_passed(scored):
    gold, report = scored
    recs = _recs(gold)
    if report["show_percentage"]:
        assert recs["best_match_pct"].between(0, 100).all()
    else:
        assert recs["best_match_pct"].isna().all()           # INV-10: rank only, never an untrusted %


def test_scoring_respects_the_user_cap(built_lake):
    gold = LakePaths(built_lake).gold
    report = score_users(gold, AS_OF, k=2, max_users=5)
    assert report["n_users"] <= 5 and _recs(gold)["user_id"].nunique() <= 5


def test_recommend_tool_reads_the_table(scored):
    gold, _ = scored
    user = _recs(gold)["user_id"].iloc[0]
    out = tools.recommend(gold, {"user_id": user, "top_n": 2})
    assert out["ok"] and 0 < len(out["rows"]) <= 2
    assert {"product_name", "category", "rank"} <= set(out["rows"][0])
    assert out["receipt"]["tool"] == "recommend" and out["receipt"]["model_version"]


def test_recommend_tool_errors_are_structured(scored, tmp_path):
    gold, _ = scored
    unknown = tools.recommend(gold, {"user_id": "0" * 64})
    assert unknown["ok"] is False and unknown["error"]["kind"] == "unknown_user"
    bad = tools.recommend(gold, {"user_id": "x' OR 1=1"})
    assert bad["ok"] is False and bad["error"]["kind"] == "invalid_request"
    missing = tools.recommend(tmp_path, {"user_id": "a" * 64})
    assert missing["ok"] is False and missing["error"]["kind"] == "not_ready"
