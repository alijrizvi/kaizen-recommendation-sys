"""Cross-sectional price elasticity per category (SPEC INV-14), with and without controls.

Usage:  uv run python scripts/estimate_elasticity.py --start 2022-01-01 --end 2023-01-01 --out reports/elasticity.json
Both versions are reported on purpose: the gap between them shows how much confounding
(better products cost more and sell more) the controls remove.
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from kaizen.demand import estimate_elasticity
from kaizen.pipeline import LakePaths


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    gold = LakePaths(args.lake).gold
    report = {
        "with_controls": estimate_elasticity(gold, args.start, args.end),
        "naive": estimate_elasticity(gold, args.start, args.end, controls=False),
    }
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
