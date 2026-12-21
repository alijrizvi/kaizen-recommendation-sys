"""Star-rating regression discontinuity.

Amazon shows ratings rounded to the nearest half star, so a product averaging 4.24 shows
4.0 stars and one averaging 4.26 shows 4.5. Near the threshold the two are alike in every
way except the stars shown, so a jump in next-month demand at the threshold is the causal
effect of the displayed half-star (a natural experiment, as in Luca's Yelp study).

Unit: a product-month snapshot. Running variable: the average rating from all reviews
before the month, minus the threshold. Outcome: log(1 + reviews during the month).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm

from kaizen.spec import invariant_params


def _snapshots(gold_dir: Path, start: str, end: str, min_reviews: int) -> pd.DataFrame:
    """One row per product and month: rating from earlier reviews, demand during the month."""
    return duckdb.sql(f"""
        WITH r AS (
            SELECT r.product_id, CAST(date_trunc('month', r.review_ts) AS DATE) AS m, r.rating
            FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
            JOIN read_parquet('{gold_dir}/dim_product.parquet') AS p USING (product_id)
            WHERE r.is_clean AND NOT r.is_synthetic AND NOT p.is_flagged
        ),
        monthly AS (SELECT product_id, m, count(*) AS n, sum(rating) AS s FROM r GROUP BY 1, 2),
        bounds AS (SELECT min(m) AS lo, max(m) AS hi FROM monthly),
        firsts AS (SELECT product_id, min(m) AS first_m FROM monthly GROUP BY 1),
        grid AS (   -- every month from the product's first review on, including silent months
            SELECT f.product_id, CAST(g.m AS DATE) AS m, f.first_m
            FROM firsts AS f, bounds AS b, generate_series(b.lo, b.hi, INTERVAL 1 MONTH) AS g(m)
            WHERE CAST(g.m AS DATE) >= f.first_m
        ),
        filled AS (
            SELECT g.product_id, g.m, g.first_m, coalesce(mo.n, 0) AS n, coalesce(mo.s, 0) AS s
            FROM grid AS g LEFT JOIN monthly AS mo USING (product_id, m)
        ),
        cum AS (
            SELECT *,
                   sum(n) OVER w - n AS n_before,
                   sum(s) OVER w - s AS s_before
            FROM filled
            WINDOW w AS (PARTITION BY product_id ORDER BY m ROWS UNBOUNDED PRECEDING)
        )
        SELECT product_id, m, n AS demand, n_before, s_before / n_before AS avg_before,
               date_diff('month', first_m, m) AS age_months
        FROM cum
        WHERE n_before >= {int(min_reviews)}
          AND m >= DATE '{start}' AND m <= DATE '{end}'
    """).df()


def _window(snaps: pd.DataFrame, thresholds: list[float], h: float) -> pd.DataFrame:
    parts = []
    for t in thresholds:
        x = snaps["avg_before"] - t
        part = snaps[(x > -h) & (x < h)].copy()
        part["x"] = x[part.index]
        part["threshold"] = t
        parts.append(part)
    df = pd.concat(parts, ignore_index=True) if parts else snaps.iloc[0:0]
    df["above"] = (df["x"] >= 0).astype(float)
    df["y"] = np.log1p(df["demand"])
    return df


def _local_linear(df: pd.DataFrame, outcome: str = "y") -> dict:
    """y = a + tau*above + b1*x + b2*x*above (+ threshold fixed effects), product-clustered SEs."""
    n_below, n_above = int((df["above"] == 0).sum()), int((df["above"] == 1).sum())
    if min(n_below, n_above) < 10:
        return {"effect": None, "n": len(df), "n_below": n_below, "n_above": n_above}
    x = pd.DataFrame({"above": df["above"], "x": df["x"], "x_above": df["x"] * df["above"]})
    if df["threshold"].nunique() > 1:
        x = x.join(pd.get_dummies(df["threshold"], prefix="t", drop_first=True, dtype=float))
    x = sm.add_constant(x, has_constant="add")
    groups = pd.factorize(df["product_id"])[0]
    res = sm.OLS(df[outcome].astype(float), x).fit(cov_type="cluster", cov_kwds={"groups": groups})
    low, high = res.conf_int().loc["above"]
    effect = float(res.params["above"])
    return {
        "effect": round(effect, 4),
        "pct_change": round(float(np.expm1(effect)) * 100, 1),
        "ci_low": round(float(low), 4),
        "ci_high": round(float(high), 4),
        "p_value": float(res.pvalues["above"]),
        "n": len(df),
        "n_below": n_below,
        "n_above": n_above,
    }


def _bunching(snaps: pd.DataFrame, thresholds: list[float], h: float, alpha: float) -> dict:
    """Density check (McCrary-style): is there a jump in how many snapshots sit just above?

    Bin the running variable (width h/5) within 2h of each threshold and fit a quasi-Poisson
    regression of bin counts on [distance, above, distance x above]; the 'above' coefficient
    is the log jump in density. Flag only if significant AND at least +10%, since with many
    rows a trivial jump would be "significant".
    """
    width = h / 5
    edges = np.arange(-2 * h, 2 * h + width / 2, width)
    centers = (edges[:-1] + edges[1:]) / 2
    rows = []
    for t in thresholds:
        counts, _ = np.histogram(snaps["avg_before"] - t, bins=edges)
        rows += [{"c": c, "x": x, "t": t} for c, x in zip(counts, centers)]
    bins = pd.DataFrame(rows)
    bins["above"] = (bins["x"] >= 0).astype(float)
    x = pd.DataFrame({"above": bins["above"], "x": bins["x"], "x_above": bins["x"] * bins["above"]})
    x = x.join(pd.get_dummies(bins["t"], prefix="t", drop_first=True, dtype=float))
    res = sm.GLM(bins["c"], sm.add_constant(x, has_constant="add"), family=sm.families.Poisson()).fit(scale="X2")
    jump = float(res.params["above"])
    p = float(res.pvalues["above"])
    return {"log_density_jump": round(jump, 4), "density_ratio": round(float(np.exp(jump)), 3),
            "p_value": p, "flagged": bool(p < alpha and np.exp(jump) > 1.10)}


def star_rating_rdd(gold_dir: Path, start: str | date, end: str | date) -> dict:
    """Causal effect of one extra displayed half-star on next-month demand (SPEC INV-15).

    Returns the pooled estimate over the rounding thresholds, one estimate per threshold,
    and diagnostics: placebo thresholds, bunching (manipulation), bandwidth sensitivity and
    balance on product age. The verdict is "inconclusive" if any diagnostic fails.
    """
    p = invariant_params("INV-15")
    h, alpha = p["bandwidth"], p["alpha"]
    snaps = _snapshots(Path(gold_dir), str(start), str(end), p["min_reviews_for_rating"])
    window = _window(snaps, p["thresholds"], h)

    pooled = {**_local_linear(window), "bandwidth": h}
    per_threshold = {
        str(t): _local_linear(window[window["threshold"] == t]) for t in p["thresholds"]
    }
    placebo = {str(t): _local_linear(_window(snaps, [t], h)) for t in p["placebo_thresholds"]}
    sensitivity = {
        str(round(b, 3)): _local_linear(_window(snaps, p["thresholds"], b)).get("effect")
        for b in (h / 2, h, 2 * h)
    }
    window["log_age"] = np.log1p(window["age_months"])
    balance = _local_linear(window, outcome="log_age")
    bunching = _bunching(snaps, p["thresholds"], h, alpha)

    reasons = []
    if pooled["effect"] is None or min(pooled["n_below"], pooled["n_above"]) < p["min_obs_per_side"]:
        reasons.append("too few observations on one side of the thresholds")
    bonferroni = alpha / max(len(placebo), 1)
    for t, res in placebo.items():
        if res.get("p_value") is not None and res["p_value"] < bonferroni:
            reasons.append(f"placebo threshold {t} shows a jump (p={res['p_value']:.3g})")
    if bunching["flagged"]:
        reasons.append(f"bunching just above thresholds (density x{bunching['density_ratio']}): possible manipulation")
    return {
        "window": [str(start), str(end)],
        "n_snapshots": len(snaps),
        "pooled": pooled,
        "per_threshold": per_threshold,
        "diagnostics": {
            "placebo": placebo,
            "bunching": bunching,
            "bandwidth_sensitivity": sensitivity,
            "balance": {"covariate": "log product age", **balance},
        },
        "verdict": "inconclusive" if reasons else "valid",
        "verdict_reasons": reasons,
    }
