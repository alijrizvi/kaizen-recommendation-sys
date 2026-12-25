"""Ask Kaizen's agent one question with the real LLM API (provider in config/agent.yaml;
needs OPENAI_API_KEY, or ANTHROPIC_API_KEY when provider is anthropic).

Usage:  uv run python scripts/ask.py "Which headphones have the best ratings?" --out reports/agent_smoke.json
Prints the answer, the tools used, the audit result and the cost. The key is read from the
environment only; it is never printed or saved.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kaizen.agent import ask
from kaizen.pipeline import LakePaths


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--traces", type=Path, default=Path("logs/traces"))
    args = parser.parse_args()
    res = ask(args.question, LakePaths(args.lake).gold, trace_dir=args.traces)
    report = {
        "trace_id": res.trace_id, "question": args.question, "answer": res.answer, "blocked": res.blocked, "retries": res.retries,
        "audit": {"passed": res.audit.passed, "checked": res.audit.checked, "ungrounded": res.audit.ungrounded},
        "tool_calls": res.tool_calls, "usage": res.usage, "cost_usd": res.cost_usd,
        "models": {"router": res.config["router"]["model"], "composer": res.config["composer"]["model"]},
    }
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
