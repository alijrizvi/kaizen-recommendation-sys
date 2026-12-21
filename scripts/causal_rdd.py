"""Star-rating regression discontinuity on Gold (SPEC INV-15).

Usage:  uv run python scripts/causal_rdd.py --start 2019-07-01 --end 2022-12-01 --out reports/causal_rdd.json
The window stays inside full data coverage (the dataset fades out during 2023, ADR-009).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kaizen.causal import star_rating_rdd
from kaizen.pipeline import LakePaths


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2019-07-01")
    parser.add_argument("--end", default="2022-12-01")
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = star_rating_rdd(LakePaths(args.lake).gold, args.start, args.end)
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
