"""Evaluate recommender baselines on Gold with a time-based split.

Usage:  uv run python scripts/evaluate_recs.py --cutoff 2023-01-01 --out reports/recs_eval.json
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from kaizen.pipeline import LakePaths
from kaizen.recsys import evaluate_models


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cutoff", type=date.fromisoformat, required=True)
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = evaluate_models(LakePaths(args.lake).gold, args.cutoff, k=args.k)
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
