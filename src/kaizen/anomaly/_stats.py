from __future__ import annotations

import math
from pathlib import Path

import duckdb
import numpy as np
from scipy.stats import chi2_contingency

from kaizen.spec import invariant_params


def burst_independence_test(gold_dir: Path, burst_min_reviews: int = 20, include_synthetic: bool = False) -> dict:
    """Chi-squared test of independence: is a review's verified status tied to high-volume days?

    A high-volume day is a product-day with at least ``burst_min_reviews`` reviews. Volume
    alone defines it (not the verified share), so the test does not assume its own answer.
    Per SPEC INV-11 the result always carries Cramér's V and n, and is marked invalid when
    any expected cell count is below the minimum.
    """
    rules = invariant_params("INV-11")
    synthetic_filter = "" if include_synthetic else "WHERE NOT is_synthetic"
    rows = duckdb.sql(f"""
        WITH r AS (
            SELECT product_id, CAST(review_ts AS DATE) AS day, verified
            FROM read_parquet('{gold_dir}/fact_review.parquet') {synthetic_filter}
        ),
        d AS (SELECT product_id, day, count(*) AS n FROM r GROUP BY 1, 2)
        SELECT d.n >= {int(burst_min_reviews)} AS high_volume_day, r.verified, count(*) AS n
        FROM r JOIN d USING (product_id, day)
        GROUP BY 1, 2
    """).fetchall()
    table = np.zeros((2, 2))
    for high, verified, n in rows:
        table[int(bool(high)), int(bool(verified))] = n
    n_total = int(table.sum())
    result = {
        "table": {
            "normal_day": {"unverified": int(table[0, 0]), "verified": int(table[0, 1])},
            "high_volume_day": {"unverified": int(table[1, 0]), "verified": int(table[1, 1])},
        },
        "n": n_total,
    }
    if (table.sum(axis=0) == 0).any() or (table.sum(axis=1) == 0).any():
        return {**result, "valid": False, "reason": "empty_row_or_column", "min_expected": 0.0}
    chi2, p_value, dof, expected = chi2_contingency(table, correction=False)
    result.update(
        chi2=float(chi2),
        p_value=float(p_value),
        dof=int(dof),
        cramers_v=math.sqrt(chi2 / n_total),  # 2x2 table: min(rows, cols) - 1 = 1
        min_expected=float(expected.min()),
    )
    if expected.min() < rules["min_expected_cell_count"]:
        return {**result, "valid": False, "reason": "expected_count_below_minimum"}
    return {**result, "valid": True, "reason": None, "significant": bool(p_value < rules["alpha"])}
