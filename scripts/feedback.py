"""Rate an answer and read the feedback report (Phase 4.7). Thin wrapper over kaizen.agent.

Usage:  uv run python scripts/feedback.py rate <trace_id> up|down ["note"]
        uv run python scripts/feedback.py report [--drafts evals/candidates.yaml]
Traces live in logs/traces/ (written by scripts/ask.py); never committed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from kaizen.agent import failures_to_golden, feedback_report, record_feedback

TRACES = Path("logs/traces")


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--traces", type=Path, default=TRACES)
    sub = parser.add_subparsers(dest="cmd", required=True)
    rate = sub.add_parser("rate")
    rate.add_argument("trace_id")
    rate.add_argument("rating", choices=["up", "down"])
    rate.add_argument("note", nargs="?", default="")
    rep = sub.add_parser("report")
    rep.add_argument("--drafts", type=Path, help="write 👎 answers as draft golden cases (YAML)")
    args = parser.parse_args(argv)
    if args.cmd == "rate":
        out = record_feedback(args.traces, args.trace_id, args.rating, args.note)
    else:
        out = feedback_report(args.traces)
        if args.drafts:
            drafts = failures_to_golden(args.traces)
            args.drafts.write_text(yaml.safe_dump({"drafts": drafts}, sort_keys=False, allow_unicode=True))
            out["drafts_written"] = len(drafts)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return out


if __name__ == "__main__":
    main()
