"""Tidy tables behind each chart. Pure functions of Gold (and Silver anomaly scores)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

_REAL = "r.is_clean AND NOT r.is_synthetic"


def category_mix_monthly(gold_dir: Path, start: date, end: date) -> pd.DataFrame:
    """Reviews per category per month (for a 100% stacked area of the category mix)."""
    return duckdb.sql(f"""
        SELECT CAST(date_trunc('month', r.review_ts) AS DATE) AS month, p.category, count(*) AS reviews
        FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
        JOIN read_parquet('{gold_dir}/dim_product.parquet') AS p USING (product_id)
        WHERE {_REAL} AND r.review_ts >= TIMESTAMP '{start}' AND r.review_ts < TIMESTAMP '{end}'
        GROUP BY 1, 2 ORDER BY 1, 2
    """).df()


def product_snapshot(gold_dir: Path, as_of: date) -> pd.DataFrame:
    """One row per unflagged product at ``as_of``: price, rating, volume, recent trend.

    trend = log((1 + reviews in last 90 days) / (1 + reviews in the 90 days before)).
    """
    df = duckdb.sql(f"""
        WITH r AS (
            SELECT product_id, rating, date_diff('day', CAST(review_ts AS DATE), DATE '{as_of}') AS age
            FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
            WHERE {_REAL} AND review_ts < TIMESTAMP '{as_of}'
        )
        SELECT p.product_id, p.product_name, p.category, CAST(p.price AS DOUBLE) AS price,
               avg(r.rating) AS avg_rating,
               count(*) FILTER (WHERE r.age <= 365) AS reviews_365,
               count(*) FILTER (WHERE r.age <= 90) AS reviews_90,
               count(*) FILTER (WHERE r.age > 90 AND r.age <= 180) AS reviews_prev_90
        FROM read_parquet('{gold_dir}/dim_product.parquet') AS p
        JOIN r USING (product_id)
        WHERE NOT p.is_flagged
        GROUP BY ALL
    """).df()
    df["trend"] = np.log1p(df["reviews_90"]) - np.log1p(df["reviews_prev_90"])
    return df.sort_values(["category", "product_id"], ignore_index=True)


def category_profile(gold_dir: Path, as_of: date) -> pd.DataFrame:
    """Per-category metrics scaled 0-1 across categories (for a radar of category 'shapes')."""
    df = duckdb.sql(f"""
        SELECT p.category,
               avg(r.rating)                                     AS avg_rating,
               avg(CASE WHEN r.verified THEN 1.0 ELSE 0.0 END)   AS verified_share,
               median(CAST(p.price AS DOUBLE))                   AS median_price,
               count(*) / count(DISTINCT p.product_id)           AS reviews_per_product,
               avg(CASE WHEN r.rating = 5 THEN 1.0 ELSE 0.0 END) AS five_star_share
        FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
        JOIN read_parquet('{gold_dir}/dim_product.parquet') AS p USING (product_id)
        WHERE NOT r.is_synthetic AND r.review_ts < TIMESTAMP '{as_of}'
        GROUP BY 1 ORDER BY 1
    """).df()
    metrics = [c for c in df.columns if c != "category"]
    scaled = df[metrics].sub(df[metrics].min()).div((df[metrics].max() - df[metrics].min()).replace(0, 1))
    long = scaled.assign(category=df["category"]).melt(id_vars="category", var_name="metric", value_name="scaled")
    raw = df.melt(id_vars="category", var_name="metric", value_name="value")
    return long.merge(raw, on=["category", "metric"])


def anomaly_scores(silver_dir: Path, gold_dir: Path) -> pd.DataFrame:
    """Isolation Forest scores with category and whether the product ended up flagged."""
    return duckdb.sql(f"""
        SELECT s.product_id, p.category, p.product_name, s.anomaly_score, s.n_reviews, p.is_flagged
        FROM read_parquet('{silver_dir}/anomaly_scores.parquet') AS s
        JOIN read_parquet('{gold_dir}/dim_product.parquet') AS p USING (product_id)
        WHERE NOT s.is_synthetic AND s.anomaly_score IS NOT NULL
        ORDER BY p.category, s.anomaly_score
    """).df()


def ablation_drops(report: dict) -> pd.DataFrame:
    """Turn an ``ablation_study`` report into one row per feature group."""
    rows = [{"group": g, "ndcg_without": v["ndcg"], "drop_pct": v["drop_pct"]}
            for g, v in report["without_group"].items()]
    return pd.DataFrame(rows).sort_values("drop_pct", ascending=False, ignore_index=True)
