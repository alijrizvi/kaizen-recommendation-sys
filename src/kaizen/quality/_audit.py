"""Category audit: what actually landed in each Kaizen category (catches taxonomy leaks)."""

from __future__ import annotations

from pathlib import Path

import duckdb

from kaizen.pipeline._config import EXCLUDED_LEVELS, EXCLUDED_MAIN_CATEGORIES


def category_audit(bronze_dir: Path, silver_dir: Path, top_paths: int = 8) -> dict:
    """Per Kaizen category: product count, most common Amazon category paths and main
    categories, and any listing of an excluded type (should be zero: status 'alert' if not).

    Found on real data in slice 4.2: Kindle novels sat inside Tablets & E-readers because
    "Kindle Store" contains the keyword "kindle". This report makes such leaks visible.
    """
    df = duckdb.sql(f"""
        WITH raw AS (
            SELECT parent_asin AS product_id,
                   json_extract_string(raw_json, '$.main_category') AS main_category,
                   CAST(json_extract(raw_json, '$.categories') AS VARCHAR) AS path_json,
                   ingested_at, line_no
            FROM read_parquet('{bronze_dir}/products/*.parquet')
            QUALIFY row_number() OVER (PARTITION BY parent_asin ORDER BY ingested_at DESC, line_no DESC) = 1
        )
        SELECT s.category, r.main_category, r.path_json
        FROM read_parquet('{silver_dir}/products.parquet') AS s
        JOIN raw AS r USING (product_id)
        WHERE s.is_valid AND s.category <> 'UNKNOWN'
    """).df()
    excluded_levels = {lvl.lower() for lvl in EXCLUDED_LEVELS}

    def is_excluded(row) -> bool:
        levels = [p.strip().strip('"').lower() for p in (row["path_json"] or "[]").strip("[]").split('","')]
        return (row["main_category"] or "") in EXCLUDED_MAIN_CATEGORIES or any(lv in excluded_levels for lv in levels)

    df["excluded"] = df.apply(is_excluded, axis=1) if len(df) else []
    categories = {}
    for cat, group in df.groupby("category"):
        categories[cat] = {
            "products": int(len(group)),
            "top_paths": {k: int(v) for k, v in group["path_json"].value_counts().head(top_paths).items()},
            "main_categories": {str(k): int(v) for k, v in group["main_category"].value_counts().items()},
            "excluded_found": int(group["excluded"].sum()),
        }
    leaks = int(df["excluded"].sum()) if len(df) else 0
    return {"status": "alert" if leaks else "ok", "excluded_found": leaks, "categories": categories}
