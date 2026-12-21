from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from kaizen.spec import invariant_params

_EPS = 1e-4  # stands in for empty bins so log() stays finite
_RANK = {"ok": 0, "watch": 1, "alert": 2}

# Monitored features: what a weekly batch of reviews looks like.
_FEATURES = {
    "rating": "categorical",          # rating inflation or a wave of 1-stars
    "verified": "categorical",        # share of verified purchases (bots are mostly unverified)
    "helpful_vote": "continuous",     # engagement with reviews
    "price": "continuous",            # price of the products being reviewed (mix shift)
    "category": "categorical",        # category mix
}


def psi(baseline, latest, bins: int = 10, categorical: bool = False) -> float:
    """Population Stability Index: sum((latest% - base%) * ln(latest% / base%)) over bins.

    Continuous features use baseline quantile bins; features with few distinct values (or
    ``categorical=True``) use one bin per value. 0 means identical distributions.
    """
    base, new = pd.Series(baseline).dropna(), pd.Series(latest).dropna()
    if not categorical:
        edges = np.unique(np.quantile(base.astype(float), np.linspace(0, 1, bins + 1)))
        categorical = len(edges) < 3
    if categorical:
        levels = sorted(set(base.astype(str)) | set(new.astype(str)))
        b = base.astype(str).value_counts(normalize=True).reindex(levels, fill_value=0).to_numpy()
        n = new.astype(str).value_counts(normalize=True).reindex(levels, fill_value=0).to_numpy()
    else:
        edges = np.concatenate(([-np.inf], edges[1:-1], [np.inf]))
        b = np.histogram(base.astype(float), edges)[0] / len(base)
        n = np.histogram(new.astype(float), edges)[0] / len(new)
    b, n = np.clip(b, _EPS, None), np.clip(n, _EPS, None)
    return float(np.sum((n - b) * np.log(n / b)))


def _status(value: float, watch: float, alert: float) -> str:
    return "alert" if value > alert else "watch" if value > watch else "ok"


def drift_report(gold_dir: Path, as_of: date, include_synthetic: bool = False) -> dict:
    """Compare reviews in [as_of - latest, as_of) with the baseline window just before it.

    Uses every real review (not only "clean" ones): the drift check must see bot waves that
    the anomaly gate later removes. Synthetic rows are excluded (INV-08).
    """
    p = invariant_params("INV-13")
    latest_start = as_of - timedelta(days=p["latest_window_days"])
    base_start = latest_start - timedelta(days=p["baseline_window_days"])
    where = "" if include_synthetic else "AND NOT r.is_synthetic"
    df = duckdb.sql(f"""
        SELECT r.review_ts, r.rating, r.verified, ln(1 + r.helpful_vote) AS helpful_vote,
               CAST(p.price AS DOUBLE) AS price, p.category
        FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
        LEFT JOIN read_parquet('{gold_dir}/dim_product.parquet') AS p USING (product_id)
        WHERE r.review_ts >= TIMESTAMP '{base_start}' AND r.review_ts < TIMESTAMP '{as_of}' {where}
    """).df()
    is_latest = df["review_ts"] >= pd.Timestamp(latest_start)
    base, latest = df[~is_latest], df[is_latest]
    report = {
        "as_of": as_of.isoformat(),
        "latest_window": [latest_start.isoformat(), as_of.isoformat()],
        "baseline_window": [base_start.isoformat(), latest_start.isoformat()],
        "n_baseline": len(base),
        "n_latest": len(latest),
    }
    min_rows = p["min_rows_per_window"]
    if len(base) < min_rows:
        # No solid picture of "normal" yet: no verdict either way.
        return {**report, "status": "insufficient_data", "features": {}, "volume": None}

    # Volume needs only a solid baseline: a collapsed latest window IS the signal (data loss),
    # so the noise floor must not hide it.
    weekly_base = len(base) / (p["baseline_window_days"] / 7)
    weekly_latest = len(latest) / (p["latest_window_days"] / 7)
    ratio = weekly_latest / weekly_base
    low, high = p["volume_ratio_range"]
    volume = {"weekly_baseline": round(weekly_base, 1), "weekly_latest": round(weekly_latest, 1),
              "ratio": round(ratio, 3), "status": "ok" if low <= ratio <= high else "alert"}

    # Distribution checks need enough rows on both sides, or noise would look like drift.
    features = {}
    for name, kind in _FEATURES.items():
        if len(latest) < min_rows:
            features[name] = {"psi": None, "status": "insufficient_data"}
            continue
        value = psi(base[name], latest[name], categorical=kind == "categorical")
        features[name] = {"psi": round(value, 4), "status": _status(value, p["psi_watch"], p["psi_alert"])}
    statuses = [f["status"] for f in features.values() if f["status"] in _RANK] + [volume["status"]]
    worst = max(statuses, key=_RANK.get)
    if worst == "ok" and len(latest) < min_rows:
        worst = "insufficient_data"
    return {**report, "status": worst, "features": features, "volume": volume}
