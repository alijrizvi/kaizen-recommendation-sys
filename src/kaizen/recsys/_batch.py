"""Batch-scored recommendations (Phase 4.3): score active users once per run, serve instantly.

Training the calibrated forest takes minutes, far too slow for a live tool call, so the
pipeline scores users ahead of time and writes gold/fact_recommendation.parquet; the
`recommend` tool only reads it (the bakery bakes overnight; mornings are grab-and-go).
"""

from __future__ import annotations

import time
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from kaizen.recsys._eval import clean_reviews
from kaizen.recsys._reranker import FEATURES, calibration_report, candidates, features, train_reranker
from kaizen.spec import invariant_params


def _backtest_calibration(reviews: pd.DataFrame, products: pd.DataFrame, t: pd.Timestamp, horizon: int,
                          n_cands: int, max_users: int, seed: int) -> dict:
    """Would this run's % be trustworthy? Train at t - 2h, check calibration on [t - h, t)."""
    t0 = t - pd.Timedelta(days=horizon)
    model = train_reranker(reviews[reviews["review_ts"] < t0], products, fit_time=t0 - pd.Timedelta(days=horizon))
    if model is None:
        return {"status": "insufficient_data", "show_percentage": False}
    history = reviews[reviews["review_ts"] < t0]
    window = reviews[(reviews["review_ts"] >= t0) & (reviews["review_ts"] < t)]
    users = sorted(set(window["user_id"]) & set(history["user_id"]))
    if len(users) > max_users:
        users = sorted(np.random.default_rng(seed).choice(users, max_users, replace=False).tolist())
    if not users:
        return {"status": "insufficient_data", "show_percentage": False}
    x = features(reviews, products, candidates(history, users, n_cands), t0)
    bought = set(zip(window["user_id"], window["product_id"]))
    y = np.array([pair in bought for pair in zip(x["user_id"], x["product_id"])])
    return {"status": "ok", **calibration_report(model.predict(x), y)}


def score_users(gold_dir: Path, as_of: date, k: int = 10, max_users: int = 10_000,
                chunk: int = 5_000, seed: int = 42) -> dict:
    """Score up to ``max_users`` users active in the year before ``as_of``; write top-``k`` each.

    Uses only reviews before ``as_of``. Never recommends a product the user has reviewed (any
    review, including ones the anomaly gate cleaned) or a flagged product. ``best_match_pct``
    is filled only if the calibration backtest passes INV-10; otherwise rank only.
    Falls back to kNN order (model_version 'knn-fallback') if there's too little data to train.
    """
    started = time.perf_counter()
    gold_dir = Path(gold_dir)
    params = invariant_params("INV-10")
    horizon, n_cands = params["horizon_days"], params["candidates_per_user"]
    t = pd.Timestamp(as_of)
    reviews, products = clean_reviews(gold_dir)
    reviews = reviews[reviews["review_ts"] < t]

    calibration = _backtest_calibration(reviews, products, t, horizon, n_cands, max_users, seed)
    model = train_reranker(reviews, products, fit_time=t - pd.Timedelta(days=horizon))
    show_pct = bool(model is not None and calibration.get("show_percentage"))
    version = (f"rf-isotonic|fit={(t - pd.Timedelta(days=horizon)).date()}|features={len(FEATURES)}"
               if model is not None else "knn-fallback")

    seen = duckdb.sql(f"""
        SELECT DISTINCT user_id, product_id FROM read_parquet('{gold_dir}/fact_review.parquet')
        WHERE NOT is_synthetic AND review_ts < TIMESTAMP '{t}'
    """).df()
    active = sorted(reviews.loc[reviews["review_ts"] >= t - pd.Timedelta(days=365), "user_id"].unique())
    if len(active) > max_users:
        active = sorted(np.random.default_rng(seed).choice(active, max_users, replace=False).tolist())

    parts = []
    for start in range(0, len(active), chunk):                  # bounded memory at any scale
        cands = candidates(reviews, active[start : start + chunk], n_cands)
        if cands.empty:
            continue
        cands = cands.merge(seen, on=["user_id", "product_id"], how="left", indicator=True)
        cands = cands[cands["_merge"] == "left_only"].drop(columns="_merge")
        x = features(reviews, products, cands, t)
        x["score"] = model.predict(x) if model is not None else np.nan
        x = x.sort_values(["user_id", "score", "knn_rank"], ascending=[True, False, True], kind="stable")
        top = x.groupby("user_id").head(k).copy()
        top["rank"] = top.groupby("user_id").cumcount() + 1
        parts.append(top[["user_id", "product_id", "rank", "score"]])
    recs = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["user_id", "product_id", "rank", "score"])
    recs["best_match_pct"] = (recs["score"] * 100).round(1) if show_pct else np.nan
    recs["model_version"] = version
    recs["as_of"] = str(as_of)
    recs["scored_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    con = duckdb.connect()
    con.register("recs", recs)
    con.execute(f"COPY recs TO '{gold_dir / 'fact_recommendation.parquet'}' (FORMAT parquet)")
    con.close()
    return {
        "as_of": str(as_of),
        "k": k,
        "n_users": int(recs["user_id"].nunique()),
        "n_rows": len(recs),
        "model_version": version,
        "show_percentage": show_pct,
        "calibration_backtest": calibration,
        "seconds": round(time.perf_counter() - started, 1),
    }
