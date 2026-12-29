"""INV-02 promotion gate: crown the new model, or hold the champion and quarantine the batch.

Usage: python scripts/promotion_gate.py --eval reports/recs_eval.json [--lake data] [--out reports/promotion.json]
Exit 0 = promoted (new champion written to gold/registry, pushed later, after the lake).
Exit 3 = held: the champion is untouched, nothing live is pushed, the candidate's scores and picks
go to gold/quarantine/<time>/ (and to Azure, when AZURE_STORAGE_ACCOUNT is set) for review.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from kaizen.pipeline import LakePaths
from kaizen.recsys import promotion_decision, served_metrics
from kaizen.spec import invariant_params

HELD = 3


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--eval", type=Path, required=True)
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    gold = LakePaths(args.lake).gold
    champion_file = gold / "registry" / "champion.json"
    champion = json.loads(champion_file.read_text()) if champion_file.exists() else None
    candidate = served_metrics(json.loads(args.eval.read_text()))
    decision = promotion_decision(candidate, champion, invariant_params("INV-02"))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report = {**decision, "candidate": candidate, "champion": champion, "decided_at": now}
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)

    if decision["promote"]:
        champion_file.parent.mkdir(parents=True, exist_ok=True)
        champion_file.write_text(json.dumps({**candidate, "promoted_at": now,
                                             "commit": os.environ.get("GITHUB_SHA", "")}, indent=2))
        return 0

    held = gold / "quarantine" / now.replace(":", "")
    held.mkdir(parents=True, exist_ok=True)
    (held / "promotion.json").write_text(text)
    shutil.copy(args.eval, held / "recs_eval.json")
    picks = gold / "fact_recommendation.parquet"
    if picks.exists():
        shutil.copy(picks, held / "fact_recommendation.parquet")
    account = os.environ.get("AZURE_STORAGE_ACCOUNT", "").strip()
    if account:
        from kaizen.cloud import adls_fs, push
        print(json.dumps(push(args.lake, "quarantine", adls_fs(account))))
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::error title=Model held (INV-02)::{', '.join(decision['violations'])} dropped; champion keeps serving")
    print(f"HELD: {decision['reason']} {decision['violations']}", file=sys.stderr)
    return HELD


if __name__ == "__main__":
    sys.exit(main())
