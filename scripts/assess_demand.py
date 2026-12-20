"""Seasonal legitimacy check on Gold: surge labels for one week + seasonal shape tests.

Usage:  uv run python scripts/assess_demand.py --week 2023-09-25 --year 2023 --out reports/demand_eval.json
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import duckdb

from kaizen.demand import assess_surges, seasonal_shape_test
from kaizen.pipeline import LakePaths


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--week", type=date.fromisoformat, required=True, help="a Monday")
    parser.add_argument("--year", type=int, required=True, help="year for the seasonal shape test")
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    gold = LakePaths(args.lake).gold
    surges = assess_surges(gold, args.week)
    categories = [r[0] for r in duckdb.sql(f"SELECT DISTINCT category FROM '{gold}/dim_product.parquet' ORDER BY 1").fetchall()]
    report = {
        "week_start": args.week.isoformat(),
        "surge_labels": surges["label"].value_counts().to_dict(),
        "not_enough_history_reasons": surges["reason"].dropna().value_counts().to_dict(),
        "top_surges": surges[surges["label"].isin(["unusual", "spurious"])]
        .assign(ratio=lambda d: d["observed"] / d["upper_bound"])
        .nlargest(10, "ratio")[["product_id", "observed", "expected", "upper_bound", "label"]]
        .round(2)
        .to_dict("records"),
        "seasonal_shape": [seasonal_shape_test(gold, args.year)]
        + [seasonal_shape_test(gold, args.year, category=c) for c in categories],
    }
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
