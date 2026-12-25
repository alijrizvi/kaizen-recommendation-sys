"""Tracing + feedback (Phase 4.7). Local JSONL, no paid service.

One trace per answer: spans for every model and tool call (time, tokens, result), totals,
cost, retries and guardrail verdicts. Feedback (up/down + note) attaches by trace_id;
down-rated answers become draft golden cases for the owner to review (feedback loop).
Never stored: SQL, tool rows, user ids or unmasked text (INV-05).
"""

from __future__ import annotations

import json
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from statistics import quantiles

from kaizen._pii import mask_pii


class Tracer:
    def __init__(self):
        self.trace_id = secrets.token_hex(8)
        self.spans: list[dict] = []
        self._t0 = time.perf_counter()

    def span(self, kind: str, name: str, started: float, **extra) -> None:
        self.spans.append({"kind": kind, "name": name, "ms": round((time.perf_counter() - started) * 1000, 1), **extra})

    def finish(self, **fields) -> dict:
        return {"trace_id": self.trace_id, "at": datetime.now(UTC).isoformat(timespec="seconds"),
                "total_ms": round((time.perf_counter() - self._t0) * 1000, 1), "spans": self.spans, **fields}


def _day_file(trace_dir: Path) -> Path:
    return Path(trace_dir) / f"traces-{datetime.now(UTC):%Y-%m-%d}.jsonl"


def write_trace(trace_dir: Path, trace: dict) -> None:
    Path(trace_dir).mkdir(parents=True, exist_ok=True)
    with _day_file(trace_dir).open("a") as f:
        f.write(json.dumps(trace, default=str) + "\n")


def _read(trace_dir: Path, pattern: str) -> list[dict]:
    return [json.loads(line) for p in sorted(Path(trace_dir).glob(pattern))
            for line in p.read_text().splitlines() if line.strip()]


def record_feedback(trace_dir: Path, trace_id: str, rating: str, note: str = "") -> dict:
    if rating not in {"up", "down"}:
        raise ValueError("rating must be 'up' or 'down'")
    if trace_id not in {t["trace_id"] for t in _read(trace_dir, "traces-*.jsonl")}:
        raise ValueError(f"unknown trace_id {trace_id!r}")
    entry = {"trace_id": trace_id, "rating": rating, "note": mask_pii(note)[:500],
             "at": datetime.now(UTC).isoformat(timespec="seconds")}
    with (Path(trace_dir) / "feedback.jsonl").open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def _latest_feedback(trace_dir: Path) -> dict[str, dict]:
    path = Path(trace_dir) / "feedback.jsonl"
    return {fb["trace_id"]: fb for fb in _read(trace_dir, "feedback.jsonl")} if path.exists() else {}


def failures_to_golden(trace_dir: Path) -> list[dict]:
    """Down-rated answers as draft golden cases: the owner fills in `expect` before adding them."""
    feedback = _latest_feedback(trace_dir)
    drafts = []
    for t in _read(trace_dir, "traces-*.jsonl"):
        fb = feedback.get(t["trace_id"])
        if fb and fb["rating"] == "down":
            drafts.append({"id": f"f-{t['trace_id'][:8]}", "question": t["question"],
                           "expect": {"kind": "TODO"}, "note": fb["note"], "source_trace": t["trace_id"],
                           "answer_was": t["answer"]})
    return drafts


def feedback_report(trace_dir: Path) -> dict:
    traces = _read(trace_dir, "traces-*.jsonl")
    feedback = _latest_feedback(trace_dir)
    n = len(traces)
    ms = sorted(t["total_ms"] for t in traces)
    pct = quantiles(ms, n=100, method="inclusive") if n > 1 else ms * 99
    thumbs = {"up": 0, "down": 0}
    for fb in feedback.values():
        thumbs[fb["rating"]] += 1
    return {"answers": n, "thumbs": thumbs,
            "latency_ms": {"p50": round(pct[49], 1), "p95": round(pct[94], 1)} if n else {},
            "avg_cost_usd": round(sum(t["cost_usd"] for t in traces) / n, 6) if n else 0.0,
            "blocked_rate": round(sum(t["blocked"] for t in traces) / n, 3) if n else 0.0,
            "retry_rate": round(sum(t["retries"] > 0 for t in traces) / n, 3) if n else 0.0,
            "uncited_rate": round(sum(not t["grounding_passed"] for t in traces) / n, 3) if n else 0.0}
