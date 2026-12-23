"""Category audit (taxonomy leak check): what landed in each Kaizen category.

Usage:  uv run python scripts/category_audit.py --out reports/category_audit.json
A leak (an excluded listing type inside a category) becomes a warning on the Actions run.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from kaizen.pipeline import LakePaths
from kaizen.quality import category_audit


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    paths = LakePaths(args.lake)
    report = category_audit(paths.bronze, paths.silver)
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    if os.environ.get("GITHUB_ACTIONS") and report["status"] != "ok":
        print(f"::warning title=Category leak::{report['excluded_found']} excluded listings inside Kaizen categories")


if __name__ == "__main__":
    main()
