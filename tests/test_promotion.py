"""INV-02 model promotion gate (Phase 5.5): a weaker model never replaces the champion."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from kaizen.recsys import promotion_decision, served_metrics
from kaizen.spec import invariant_params

ROOT = Path(__file__).resolve().parents[1]
PARAMS = invariant_params("INV-02")


def _eval(ndcg=0.059, precision=0.020, model="rf_reranker"):
    report = {"popularity": {"ndcg@5": 0.029, "precision@5": 0.010, "coverage": 0.01},
              "item_knn": {"ndcg@5": 0.033, "precision@5": 0.012, "coverage": 0.85}}
    if model == "rf_reranker":
        report["rf_reranker"] = {"ndcg@5": ndcg, "precision@5": precision, "coverage": 0.49}
    else:
        report["rf_reranker"] = {"status": "insufficient_data"}
    return report


def test_spec_names_the_tracked_metrics():
    # owner decision 2026-12-29: both are "how good are the picks"; calibration stays under INV-10
    assert PARAMS["tracked_metrics"] == ["ndcg@5", "precision@5"] and PARAMS["max_relative_drop"] == 0.1


def test_served_metrics_follow_the_model_that_actually_serves():
    assert served_metrics(_eval())["model"] == "rf_reranker"
    fallback = served_metrics(_eval(model="knn"))                 # forest couldn't train -> kNN serves
    assert fallback["model"] == "item_knn" and fallback["metrics"]["ndcg@5"] == 0.033


def test_first_model_becomes_champion():
    d = promotion_decision(served_metrics(_eval()), None, PARAMS)
    assert d["promote"] is True and d["reason"] == "first_champion"


@pytest.mark.parametrize("ndcg, precision, promote", [
    (0.059, 0.020, True),        # same
    (0.070, 0.025, True),        # better
    (0.0531, 0.020, True),       # 10% drop is allowed ("more than 10%" blocks)
    (0.0530, 0.020, False),      # 10.2% drop on the primary metric
    (0.059, 0.0170, False),      # 15% drop on precision alone
])
def test_blocks_any_tracked_metric_dropping_more_than_10_percent(ndcg, precision, promote):
    champion = served_metrics(_eval())
    d = promotion_decision(served_metrics(_eval(ndcg, precision)), champion, PARAMS)
    assert d["promote"] is promote
    if not promote:
        assert d["reason"] == "metric_drop" and d["violations"]


def test_falling_back_to_knn_is_a_downgrade_that_gets_blocked():
    d = promotion_decision(served_metrics(_eval(model="knn")), served_metrics(_eval()), PARAMS)
    assert d["promote"] is False and "ndcg@5" in d["violations"]


def test_a_missing_metric_blocks_rather_than_passes():
    candidate = {"model": "rf_reranker", "metrics": {"ndcg@5": 0.06}}        # precision@5 missing
    d = promotion_decision(candidate, served_metrics(_eval()), PARAMS)
    assert d["promote"] is False and d["reason"] == "metric_missing"


def _run_gate(tmp_path: Path, report: dict, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    reports = tmp_path / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "recs_eval.json").write_text(json.dumps(report))
    env = {"PATH": "/usr/bin:/bin", "AZURE_STORAGE_ACCOUNT": "", **(env_extra or {})}
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/promotion_gate.py"), "--eval", str(reports / "recs_eval.json"),
         "--lake", str(tmp_path / "data"), "--out", str(reports / "promotion.json")],
        capture_output=True, text=True, env=env, cwd=ROOT,
    )


def test_gate_script_crowns_then_holds_and_quarantines(tmp_path):
    gold = tmp_path / "data" / "03_processed"
    gold.mkdir(parents=True)
    (gold / "fact_recommendation.parquet").write_bytes(b"candidate picks")

    first = _run_gate(tmp_path, _eval())
    assert first.returncode == 0, first.stderr
    champion = json.loads((gold / "registry" / "champion.json").read_text())
    assert champion["model"] == "rf_reranker" and champion["metrics"]["ndcg@5"] == 0.059

    worse = _run_gate(tmp_path, _eval(ndcg=0.040))
    assert worse.returncode == 3                                             # a distinct "held" exit code
    assert json.loads((gold / "registry" / "champion.json").read_text()) == champion   # champion untouched
    (held,) = (gold / "quarantine").iterdir()
    assert {p.name for p in held.iterdir()} == {"promotion.json", "recs_eval.json", "fact_recommendation.parquet"}
    assert json.loads((tmp_path / "reports" / "promotion.json").read_text())["promote"] is False


def test_registry_and_quarantine_are_their_own_lake_layers():
    from kaizen.cloud import LAYERS

    assert {"registry", "quarantine"} <= set(LAYERS)
    assert {"review_index", "registry", "quarantine"} <= set(LAYERS["gold"]["exclude"])   # gold push never moves them


def test_weekly_job_gates_before_any_push_and_crowns_last():
    from kaizen.cloud.weekly import DEFAULTS, lean_steps

    names = [s.name for s in lean_steps(DEFAULTS)]
    gate = names.index("promotion_gate")
    assert names.index("evaluate") < gate and names.index("pull_registry") < gate
    assert all(gate < i for i, n in enumerate(names) if n.startswith("push_"))
    assert names[-1] == "push_registry"                                      # champion moves only after the lake


def test_github_pipeline_gates_before_its_push():
    wf = (ROOT / ".github/workflows/pipeline.yml").read_text()
    assert wf.index("scripts/promotion_gate.py") < wf.index("lake_sync.py push")
    assert "push --layer registry" in wf
