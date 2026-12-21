from __future__ import annotations

import warnings
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import nbinom, poisson

from kaizen.spec import invariant_params

_COLUMNS = ["product_id", "week_start", "observed", "expected", "upper_bound", "flagged_that_week", "label", "reason"]


def _weekly_counts(gold_dir: Path, include_synthetic: bool) -> pd.DataFrame:
    where = "" if include_synthetic else "WHERE NOT is_synthetic"
    return duckdb.sql(f"""
        SELECT product_id,
               CAST(date_trunc('week', review_ts) AS DATE)     AS week,
               count(*)                                        AS n,
               sum(CASE WHEN is_clean THEN 0 ELSE 1 END)       AS n_unclean
        FROM read_parquet('{gold_dir}/fact_review.parquet') {where}
        GROUP BY 1, 2
    """).df()


def _flagged_products(gold_dir: Path, week_start: date) -> set[str]:
    """Products flagged for the whole listing (no date) or flagged during this week."""
    week_end = week_start + timedelta(days=6)
    rows = duckdb.sql(f"""
        SELECT DISTINCT product_id FROM read_parquet('{gold_dir}/fact_anomaly_flag.parquet')
        WHERE flagged_on IS NULL
           OR CAST(flagged_on AS DATE) BETWEEN DATE '{week_start}' AND DATE '{week_end}'
    """).fetchall()
    return {r[0] for r in rows}


def _design(weeks: pd.Series, first_week: pd.Timestamp) -> np.ndarray:
    """Intercept + yearly trend + quarter-of-year dummies (Q1 is the baseline season)."""
    trend = ((weeks - first_week).dt.days / 365.25).to_numpy()
    quarter = weeks.dt.quarter.to_numpy()
    return np.column_stack([np.ones(len(weeks)), trend, *[(quarter == q).astype(float) for q in (2, 3, 4)]])


def _upper_bound(mu: float, alpha: float, interval: float) -> float:
    """Upper end of the two-sided prediction interval for a count with mean mu."""
    q = 1 - (1 - interval) / 2
    if alpha <= 1e-8:
        return float(poisson.ppf(q, mu))
    size = 1 / alpha
    return float(nbinom.ppf(q, size, size / (size + mu)))


def _fit_one(history: pd.DataFrame, target: pd.Timestamp, interval: float) -> tuple[float, float] | None:
    """Negative Binomial first; if its dispersion runs to zero (no extra spread, so the fit
    fails at the boundary), fall back to Poisson, which is the same model with alpha = 0."""
    first = history["week"].min()
    y = history["n"].to_numpy()
    x = _design(history["week"], first)
    x_target = _design(pd.Series([target]), first)
    for model, has_alpha in ((sm.NegativeBinomial, True), (sm.Poisson, False)):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                result = model(y, x).fit(disp=0, maxiter=300)
            except (np.linalg.LinAlgError, ValueError):
                continue
        if not result.mle_retvals.get("converged", False):
            continue
        params = np.asarray(result.params)
        beta, alpha = (params[:-1], float(params[-1])) if has_alpha else (params, 0.0)
        mu = float(np.exp(x_target @ beta)[0])
        if np.isfinite(mu) and alpha >= 0:
            return mu, _upper_bound(mu, alpha, interval)
    return None


def assess_surges(gold_dir: Path, week_start: date, include_synthetic: bool = False) -> pd.DataFrame:
    """Label each product's demand in the week starting ``week_start`` (a Monday).

    Each product is compared with its own past: a Negative Binomial model of its weekly
    review counts (seasons = quarters, plus a yearly trend), fitted on weeks before the
    target week only (no leakage, INV-06). Labels follow SPEC INV-09:
    - ``normal``: at or below the upper prediction bound, or below the volume floor
      (``min_observed_reviews``: a jump from 0 to 1 review is noise, not demand)
    - ``unusual``: above the bound, nothing flagged
    - ``spurious``: above the bound and the anomaly gate flagged the product that week
    - ``not_enough_history``: fewer prior same-season quarters than required, or no fit
    """
    if week_start.weekday() != 0:
        raise ValueError(f"week_start must be a Monday, got {week_start} ({week_start:%A})")
    params = invariant_params("INV-09")
    interval, min_seasons = params["prediction_interval"], params["min_history_seasons"]
    min_volume = params["min_observed_reviews"]
    gold_dir = Path(gold_dir)
    weekly = _weekly_counts(gold_dir, include_synthetic)
    weekly["week"] = pd.to_datetime(weekly["week"])
    target = pd.Timestamp(week_start)
    flagged = _flagged_products(gold_dir, week_start)
    product_ids = duckdb.sql(f"SELECT product_id FROM '{gold_dir}/dim_product.parquet' ORDER BY 1").fetchall()

    by_product = {pid: g for pid, g in weekly.groupby("product_id")}
    empty = weekly.iloc[0:0]
    rows = []
    for (pid,) in product_ids:
        mine = by_product.get(pid, empty)
        now = mine[mine["week"] == target]
        observed = int(now["n"].sum())
        flagged_now = pid in flagged or int(now["n_unclean"].sum()) > 0
        past = mine[mine["week"] < target]
        base = {"product_id": pid, "week_start": week_start, "observed": observed,
                "expected": np.nan, "upper_bound": np.nan, "flagged_that_week": flagged_now}
        if past.empty:
            rows.append({**base, "label": "not_enough_history", "reason": "no_reviews_before_week"})
            continue
        # Fill silent weeks with zeros, from the product's first review to the week before.
        full = pd.DataFrame({"week": pd.date_range(past["week"].min(), target - pd.Timedelta(days=7), freq="7D")})
        history = full.merge(past[["week", "n"]], on="week", how="left").fillna({"n": 0})
        same_season = history.loc[history["week"].dt.quarter == target.quarter, "week"].dt.year.nunique()
        if same_season < min_seasons:
            rows.append({**base, "label": "not_enough_history", "reason": f"only_{same_season}_prior_seasons"})
            continue
        fit = _fit_one(history, target, interval)
        if fit is None:
            rows.append({**base, "label": "not_enough_history", "reason": "model_did_not_converge"})
            continue
        expected, upper = fit
        reason = None
        if observed <= upper:
            label = "normal"
        elif observed < min_volume:
            label, reason = "normal", "below_min_volume"   # 0 -> 1 review is noise, not a surge
        else:
            label = "spurious" if flagged_now else "unusual"
        rows.append({**base, "expected": expected, "upper_bound": upper, "label": label, "reason": reason})
    return pd.DataFrame(rows, columns=_COLUMNS)
