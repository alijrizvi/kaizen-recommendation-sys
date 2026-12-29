"""The weekly Azure job: a lean refresh of the lake (Phase 5.4, ADR-014).

    main()      # inside the container: run every step, stop at the first failure, push only if all passed

Lean on purpose (owner, 2026-12-28): the job has 8 GiB of memory, so it runs only the production
steps (fresh data, quality checks, batch scores, promotion gate, review index). Heavy research (ablation, synthetic
attacks, causal study, notebook report) stays on GitHub's 16 GB runner, which runs on every merge.
Each step logs one JSON line (time, peak memory, free disk) so Log Analytics shows where a run hurt.
"""

from __future__ import annotations

import json
import os
import resource
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable

__all__ = ["DEFAULTS", "Step", "lean_steps", "main", "run_steps"]

# Same defaults as .github/workflows/pipeline.yml (a test keeps them in step).
DEFAULTS = {"REPLAY_UNTIL": "2023-09-30", "EVAL_CUTOFF": "2023-01-01"}


@dataclass(frozen=True)
class Step:
    name: str
    argv: list[str]
    timeout_min: int
    required: bool = True       # optional steps may fail without stopping the run


def lean_steps(env: dict[str, str]) -> list[Step]:
    py = sys.executable
    until, cutoff = env["REPLAY_UNTIL"], env["EVAL_CUTOFF"]
    sync = [py, "scripts/lake_sync.py"]
    return [
        Step("download", [py, "scripts/download_amazon.py", "--out", "data/01_raw/source"], 30),
        Step("pipeline", [py, "scripts/run_pipeline.py", "--replay-until", until], 30),
        Step("category_audit", [py, "scripts/category_audit.py", "--out", "reports/category_audit.json"], 10),
        Step("drift", [py, "scripts/check_drift.py", "--as-of", until, "--out", "reports/drift.json"], 10),
        Step("score_recommendations",
             [py, "scripts/score_recommendations.py", "--as-of", cutoff, "--out", "reports/recommendations.json"], 20),
        Step("evaluate", [py, "scripts/evaluate_recs.py", "--cutoff", cutoff, "--out", "reports/recs_eval.json"], 20),
        Step("pull_registry", sync + ["pull", "--layer", "registry"], 5, required=False),  # first run: no champion
        # INV-02: exit 3 holds the champion; the run stops here, so nothing live is pushed this week
        Step("promotion_gate",
             [py, "scripts/promotion_gate.py", "--eval", "reports/recs_eval.json", "--out", "reports/promotion.json"], 5),
        Step("pull_index", sync + ["pull", "--layer", "index"], 10, required=False),   # first run: nothing there yet
        Step("build_review_index",
             [py, "scripts/build_review_index.py", "--budget-minutes", "60", "--out", "reports/review_index.json"], 65),
        Step("push_silver", sync + ["push", "--layer", "silver"], 15),
        Step("push_gold", sync + ["push", "--layer", "gold"], 15),
        Step("push_index", sync + ["push", "--layer", "index"], 15),
        Step("push_registry", sync + ["push", "--layer", "registry"], 5),   # crown the champion last
    ]


def _subprocess(argv: list[str], timeout: int) -> int:
    try:
        return subprocess.run(argv, timeout=timeout * 60).returncode
    except subprocess.TimeoutExpired:
        return 124


def run_steps(steps: list[Step], run: Callable[[list[str], int], int] = _subprocess,
              log: Callable[[dict], None] = lambda line: print(json.dumps(line), flush=True)) -> dict:
    started = time.monotonic()
    for step in steps:
        t0 = time.monotonic()
        code = run(step.argv, step.timeout_min)
        log({
            "step": step.name,
            "ok": code == 0,
            "exit_code": code,
            "seconds": round(time.monotonic() - t0, 1),
            "peak_child_rss_mb": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024),
            "disk_free_gb": round(shutil.disk_usage(".").free / 2**30, 2),
        })
        if code != 0 and step.required:
            return {"ok": False, "failed": step.name, "minutes": round((time.monotonic() - started) / 60, 1)}
    return {"ok": True, "failed": None, "minutes": round((time.monotonic() - started) / 60, 1)}


def main(run: Callable[[list[str], int], int] = _subprocess) -> dict:
    if not os.environ.get("AZURE_STORAGE_ACCOUNT", "").strip():
        raise SystemExit("AZURE_STORAGE_ACCOUNT is not set: the weekly job has no lake to refresh")
    env = {key: os.environ.get(key, default) for key, default in DEFAULTS.items()}
    summary = run_steps(lean_steps(env), run=run)
    print(json.dumps({"weekly_job": summary, **env}), flush=True)
    if not summary["ok"]:
        raise SystemExit(1)
    return summary
