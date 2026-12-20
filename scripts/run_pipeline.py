"""Run one replay step: ingest up to --replay-until, rebuild Silver and Gold, print the report.

Usage:  uv run python scripts/run_pipeline.py --replay-until 2021-01-03
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

from kaizen.pipeline import run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay-until", type=date.fromisoformat, required=True)
    parser.add_argument("--source", type=Path, default=Path("data/01_raw/source"))
    parser.add_argument("--lake", type=Path, default=Path("data"))
    args = parser.parse_args()
    report = run_pipeline(args.source, args.lake, replay_until=args.replay_until)
    print(json.dumps(asdict(report), indent=2))


if __name__ == "__main__":
    main()
