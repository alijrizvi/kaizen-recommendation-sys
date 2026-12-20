from __future__ import annotations

import math
from pathlib import Path

import duckdb
import numpy as np
from scipy.stats import chisquare

from kaizen.spec import invariant_params


def seasonal_shape_test(gold_dir: Path, year: int, category: str | None = None, include_synthetic: bool = False) -> dict:
    """Chi-squared goodness of fit: does ``year``'s monthly review shape match prior years?

    Expected counts = this year's total spread by the average monthly share of the prior
    years (each prior year weighted equally). Only months present in ``year`` are compared,
    so a partial year (the replay ends in September) still works. Per SPEC INV-11 the
    result carries Cohen's w and n and is invalid when an expected count is too small.
    """
    rules = invariant_params("INV-11")
    min_years = invariant_params("INV-09")["min_history_seasons"]
    filters = [] if include_synthetic else ["NOT r.is_synthetic"]
    if category is not None:
        filters.append(f"p.category = '{category.replace(chr(39), chr(39) * 2)}'")
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    rows = duckdb.sql(f"""
        SELECT year(r.review_ts) AS y, month(r.review_ts) AS m, count(*) AS n
        FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
        JOIN read_parquet('{gold_dir}/dim_product.parquet') AS p USING (product_id)
        {where}
        GROUP BY 1, 2
    """).fetchall()
    counts: dict[int, np.ndarray] = {}
    for y, m, n in rows:
        counts.setdefault(int(y), np.zeros(12))[int(m) - 1] = n
    base = {"year": year, "category": category}
    prior = [y for y in counts if y < year and counts[y].sum() > 0]
    if year not in counts or len(prior) < min_years:
        return {**base, "valid": False, "reason": "not_enough_history", "n": int(counts.get(year, np.zeros(12)).sum())}

    observed_all = counts[year]
    months = np.flatnonzero(observed_all > 0) if observed_all.sum() else np.arange(12)
    months = np.arange(months.min(), months.max() + 1)  # keep zero months inside the observed span
    shares = np.mean([counts[y] / counts[y].sum() for y in prior], axis=0)[months]
    observed = observed_all[months]
    n = int(observed.sum())
    result = {**base, "n": n, "months": [int(m) + 1 for m in months], "prior_years": sorted(prior),
              "observed": observed.astype(int).tolist()}
    if shares.sum() == 0 or (shares == 0).any():
        return {**result, "valid": False, "reason": "expected_count_below_minimum", "min_expected": 0.0}
    expected = n * shares / shares.sum()
    chi2, p_value = chisquare(observed, expected)
    result.update(
        expected=[round(float(e), 2) for e in expected],
        chi2=float(chi2),
        p_value=float(p_value),
        dof=len(months) - 1,
        cohens_w=math.sqrt(chi2 / n) if n else 0.0,   # effect size: 0.1 small, 0.3 medium, 0.5 large
        min_expected=float(expected.min()),
    )
    if expected.min() < rules["min_expected_cell_count"]:
        return {**result, "valid": False, "reason": "expected_count_below_minimum"}
    return {**result, "valid": True, "reason": None, "significant": bool(p_value < rules["alpha"])}
