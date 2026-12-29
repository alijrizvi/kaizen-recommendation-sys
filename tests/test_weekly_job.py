"""The weekly Azure job (Phase 5.4, ADR-014): a lean refresh, in order, that never pushes a broken lake."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from kaizen.cloud.weekly import DEFAULTS, lean_steps, run_steps

ROOT = Path(__file__).resolve().parents[1]


def _names(steps):
    return [s.name for s in steps]


def test_lean_refresh_runs_the_production_steps_in_order():
    names = _names(lean_steps(DEFAULTS))
    assert names[0] == "download"
    assert names.index("pipeline") < names.index("score_recommendations") < names.index("build_review_index")
    assert names.index("pull_index") < names.index("build_review_index")    # reuse the index, don't rebuild
    assert names[-4:] == ["push_silver", "push_gold", "push_index", "push_registry"]   # the lake moves last


def test_research_steps_stay_on_github():
    # owner decision 2026-12-28: heavy research runs on GitHub's 16 GB runner, not in the 8 GiB job
    argv = " ".join(" ".join(s.argv) for s in lean_steps(DEFAULTS))
    for research in ("ablation", "evaluate_anomaly", "causal_rdd", "nbconvert", "ask.py", "record_evals"):
        assert research not in argv


def test_defaults_match_the_github_pipeline():
    # same replay dates in both places, so the cloud and GitHub lakes agree
    env = yaml.safe_load((ROOT / ".github/workflows/pipeline.yml").read_text())["env"]
    for key, value in DEFAULTS.items():
        assert re.search(rf"'{re.escape(value)}'", env[key]), key


def test_dates_come_from_the_environment():
    steps = lean_steps({**DEFAULTS, "REPLAY_UNTIL": "2023-06-30"})
    pipeline = next(s for s in steps if s.name == "pipeline")
    assert pipeline.argv[-1] == "2023-06-30"


class _Fake:
    def __init__(self, fail_on: str | None = None):
        self.calls, self.fail_on = [], fail_on

    def __call__(self, argv, timeout):
        self.calls.append(" ".join(argv))
        return 1 if self.fail_on and self.fail_on in " ".join(argv) else 0


def test_a_failed_step_stops_the_run_before_any_push():
    fake = _Fake(fail_on="score_recommendations")
    summary = run_steps(lean_steps(DEFAULTS), run=fake, log=lambda _: None)
    assert summary["ok"] is False and summary["failed"] == "score_recommendations"
    assert not any("lake_sync.py push" in c for c in fake.calls)              # a broken lake never reaches Azure


def test_a_missing_cloud_index_is_not_fatal():
    fake = _Fake(fail_on="pull --layer index")                              # first run: nothing in Azure yet
    summary = run_steps(lean_steps(DEFAULTS), run=fake, log=lambda _: None)
    assert summary["ok"] is True and any("push --layer index" in c for c in fake.calls)


def test_every_step_logs_time_memory_and_disk():
    lines = []
    run_steps(lean_steps(DEFAULTS)[:2], run=_Fake(), log=lines.append)
    assert len(lines) == 2
    for line in lines:
        assert {"step", "ok", "seconds", "peak_child_rss_mb", "disk_free_gb"} <= set(line)


def test_job_refuses_to_run_without_a_lake(monkeypatch):
    from kaizen.cloud.weekly import main

    monkeypatch.delenv("AZURE_STORAGE_ACCOUNT", raising=False)
    with pytest.raises(SystemExit, match="AZURE_STORAGE_ACCOUNT"):
        main(run=_Fake())


def test_script_is_thin():
    script = (ROOT / "scripts/weekly_job.py").read_text()
    assert "from kaizen.cloud.weekly import main" in script and len(script.splitlines()) < 25
