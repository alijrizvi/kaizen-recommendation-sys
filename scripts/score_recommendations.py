"""Batch-score recommendations into gold/fact_recommendation.parquet (Phase 4.3).

Usage:  uv run python scripts/score_recommendations.py --as-of 2023-01-01 --out reports/recommendations.json
The `recommend` tool reads the table; this step does the slow part once per run.
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from kaizen.pipeline import LakePaths
from kaizen.recsys import score_users


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--max-users", type=int, default=10_000)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = score_users(LakePaths(args.lake).gold, args.as_of, k=args.k, max_users=args.max_users)
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
