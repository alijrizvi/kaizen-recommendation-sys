"""Ablation: which feature groups drive the re-ranker? (Retrain without each group.)

Usage:  uv run python scripts/ablation.py --cutoff 2023-01-01 --out reports/ablation.json
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from kaizen.pipeline import LakePaths
from kaizen.recsys import ablation_study


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cutoff", type=date.fromisoformat, required=True)
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    text = json.dumps(ablation_study(LakePaths(args.lake).gold, args.cutoff), indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
