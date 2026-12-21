from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm

from kaizen.spec import invariant_params

_CONTROLS = ["pre_rating", "log_age_years"]


def _interpret(b: float, low: float, high: float) -> str:
    """Plain-language reading of an elasticity and its confidence interval (INV-14)."""
    if low <= 0 <= high:
        return "not_distinguishable_from_zero"
    if b >= 0:
        return "confounded"          # never "higher prices raise demand": quality/brand drive both
    return "elastic" if b < -1 else "inelastic"


def _demand_table(gold_dir: Path, start: date, end: date, include_synthetic: bool) -> pd.DataFrame:
    synthetic = "" if include_synthetic else "AND NOT r.is_synthetic"
    df = duckdb.sql(f"""
        WITH r AS (
            SELECT product_id, review_ts, rating
            FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
            WHERE r.is_clean {synthetic}
        )
        SELECT p.product_id, p.category, CAST(p.price AS DOUBLE) AS price,
               count(*) FILTER (WHERE r.review_ts >= TIMESTAMP '{start}' AND r.review_ts < TIMESTAMP '{end}') AS demand,
               avg(r.rating) FILTER (WHERE r.review_ts < TIMESTAMP '{start}')   AS pre_rating,
               min(r.review_ts)                                                AS first_review
        FROM read_parquet('{gold_dir}/dim_product.parquet') AS p
        JOIN r USING (product_id)
        WHERE NOT p.is_flagged AND p.price > 0
        GROUP BY 1, 2, 3
    """).df()
    df = df[df["demand"] > 0].copy()
    age_days = (pd.Timestamp(start) - pd.to_datetime(df["first_review"])).dt.days.clip(lower=0)
    df["log_age_years"] = np.log1p(age_days / 365.25)
    df["pre_rating"] = df["pre_rating"].fillna(df.groupby("category")["pre_rating"].transform("mean")).fillna(4.0)
    df["log_price"] = np.log(df["price"])
    df["log_demand"] = np.log(df["demand"])
    return df


def _fit(df: pd.DataFrame, controls: bool, dummies: list[str], min_n: int, confidence: float) -> dict:
    n = len(df)
    if n < min_n:
        return {"status": "insufficient_data", "n": n}
    cols = ["log_price"] + (_CONTROLS if controls else []) + dummies
    x = sm.add_constant(df[cols].astype(float), has_constant="add")
    result = sm.OLS(df["log_demand"].astype(float), x).fit(cov_type="HC3")   # robust to uneven noise
    b = float(result.params["log_price"])
    low, high = (float(v) for v in result.conf_int(alpha=1 - confidence).loc["log_price"])
    return {
        "status": "ok",
        "n": n,
        "elasticity": round(b, 4),
        "ci_low": round(low, 4),
        "ci_high": round(high, 4),
        "p_value": float(result.pvalues["log_price"]),
        "r2": round(float(result.rsquared), 4),
        "interpretation": _interpret(b, low, high),
    }


def estimate_elasticity(
    gold_dir: Path,
    start: date,
    end: date,
    controls: bool = True,
    include_synthetic: bool = False,
) -> dict:
    """Cross-sectional price elasticity of demand per category (and pooled), SPEC INV-14.

    Model: log(reviews in [start, end)) = a + b * log(price) [+ pre-window rating + log age].
    ``b`` is the elasticity: a 1% higher price goes with a b% change in demand. Demand is
    proxied by review counts; controls use only reviews *before* the window, so demand
    cannot feed back into them. Robust (HC3) standard errors. This is an association across
    products, not the effect of changing one product's price (no price history in v1).

    Known limit (validated on synthetic data with a planted -1.5): the rating is a noisy
    proxy for quality, so controls remove most but not all confounding (estimates near
    -1.35; the CI covered the truth 3/10 times). The CI measures sampling noise only.
    """
    params = invariant_params("INV-14")
    min_n, confidence = params["min_products_per_category"], params["confidence"]
    df = _demand_table(Path(gold_dir), start, end, include_synthetic)
    categories = {
        cat: _fit(group, controls, [], min_n, confidence) for cat, group in sorted(df.groupby("category"))
    }
    dummies = pd.get_dummies(df["category"], prefix="cat", drop_first=True, dtype=float)
    pooled = _fit(pd.concat([df, dummies], axis=1), controls, list(dummies.columns), min_n, confidence)
    return {
        "window": [start.isoformat(), end.isoformat()],
        "controls": _CONTROLS if controls else [],
        "demand_proxy": "clean reviews in window (products with at least one)",
        "categories": categories,
        "pooled": pooled,
    }
