"""Batch drift check (SPEC INV-13): latest window vs baseline, per feature + review volume.

Usage:  uv run python scripts/check_drift.py --as-of 2023-09-30 --out reports/drift.json
Alerts become warnings on the GitHub Actions run page; the run itself never fails on drift
(ADR-011: training continues, a human reviews).
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import date
from pathlib import Path

from kaizen.pipeline import LakePaths
from kaizen.quality import drift_report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = drift_report(LakePaths(args.lake).gold, args.as_of)
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    if os.environ.get("GITHUB_ACTIONS") and report["status"] in {"watch", "alert"}:
        issues = [f"{k} PSI {v['psi']}" for k, v in report["features"].items() if v["status"] in {"watch", "alert"}]
        if report["volume"] and report["volume"]["status"] == "alert":
            issues.append(f"volume ratio {report['volume']['ratio']}")
        print(f"::warning title=Data drift ({report['status']})::{'; '.join(issues)} - review before promoting a model")


if __name__ == "__main__":
    main()
