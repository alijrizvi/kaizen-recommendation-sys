"""Record the golden eval set against the real models (spends API credits; run by hand).

Usage:  uv run python scripts/record_evals.py --out-dir evals/cassettes [--max-cost 0.50] [--only m01,r01]
Writes one cassette per case plus evals/scorecard.json (replayed + scored with INV-16 bars).
Stops early if spending would pass --max-cost. The API key is read from the environment only.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kaizen.evals import load_golden, record_case, replay_case, score_case, scorecard
from kaizen.pipeline import LakePaths


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out-dir", type=Path, default=Path("evals/cassettes"))
    parser.add_argument("--max-cost", type=float, default=0.50, help="USD budget guard for the whole run")
    parser.add_argument("--only", help="comma-separated case ids")
    args = parser.parse_args(argv)
    gold = LakePaths(args.lake).gold
    cases = load_golden()
    if args.only:
        cases = [c for c in cases if c["id"] in set(args.only.split(","))]
    args.out_dir.mkdir(parents=True, exist_ok=True)

    spent, rows, per_case = 0.0, [], []
    for case in cases:
        if spent >= args.max_cost:
            print(f"budget guard: stopped at ${spent:.4f} before {case['id']}")
            break
        cas = record_case(case, gold)
        spent += cas["result"]["cost_usd"]
        (args.out_dir / f"{case['id']}.json").write_text(json.dumps(cas, indent=2, default=str))
        verdict = score_case(case, replay_case(cas), cas)
        rows.append(verdict)
        per_case.append({"id": case["id"], "cost_usd": cas["result"]["cost_usd"], **verdict})
        print(f"{case['id']}: ${cas['result']['cost_usd']:.4f} {verdict}")
    card = scorecard(rows) | {"cost_usd": round(spent, 4), "per_case": per_case}
    (args.out_dir.parent / "scorecard.json").write_text(json.dumps(card, indent=2))
    print(json.dumps({k: card[k] for k in ("ok", "cases", "groups", "cost_usd", "reason")}, indent=2))
    return card


if __name__ == "__main__":
    main()
