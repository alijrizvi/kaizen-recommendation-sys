"""Phase 4.7: tracing + feedback. Every answer leaves a trace (what ran, how long, tokens, cost,
checks); a 👍/👎 attaches to it; 👎 answers become draft golden cases for the owner to review.
Local JSONL files only (no paid service); PII masked; no SQL; no user ids.
"""

from __future__ import annotations

import json

import pytest

from kaizen.agent import ask, failures_to_golden, feedback_report, record_feedback
from kaizen.agent._llm import LLMReply, ScriptedLLM, ToolCall
from kaizen.pipeline import LakePaths

AS_OF = "2022-06-30"


@pytest.fixture
def gold(built_lake):
    return LakePaths(built_lake).gold


def _call(name, **args):
    return LLMReply(text=None, tool_calls=[ToolCall(id=f"c-{name}", name=name, args=args)],
                    usage={"input_tokens": 900, "output_tokens": 40})


def _say(text):
    return LLMReply(text=text, tool_calls=[], usage={"input_tokens": 1500, "output_tokens": 120})


def _ask(gold, tmp_path, question="Best rated?", **kw):
    router = ScriptedLLM([_call("query_metric", metric="bayesian_rating", top_n=1, as_of=AS_OF), _say("done")])
    composer = ScriptedLLM([lambda ev: _say(f"Top pick is rated {ev[0]['rows'][0]['display']}.")])
    return ask(question, gold, router=router, composer=composer, trace_dir=tmp_path, **kw)


def _traces(tmp_path):
    return [json.loads(line) for f in sorted(tmp_path.glob("traces-*.jsonl")) for line in f.read_text().splitlines()]


def test_every_answer_leaves_a_trace(gold, tmp_path):
    result = _ask(gold, tmp_path)
    (trace,) = _traces(tmp_path)
    assert trace["trace_id"] == result.trace_id and len(trace["trace_id"]) == 16
    kinds = [(s["kind"], s["name"]) for s in trace["spans"]]
    assert kinds == [("llm", "router"), ("tool", "query_metric"), ("llm", "router"), ("llm", "composer")]
    assert all(s["ms"] >= 0 for s in trace["spans"]) and trace["total_ms"] >= 0
    assert trace["cost_usd"] == result.cost_usd and trace["audit_passed"] and not trace["blocked"]
    assert trace["spans"][1]["result_kind"] == "ok" and trace["models"]["router"]


def test_traces_hold_no_pii_sql_or_user_ids(gold, tmp_path):
    _ask(gold, tmp_path, question="I'm ali.test@example.com, best rated?", user_id="f" * 64)
    blob = (tmp_path / next(p.name for p in tmp_path.glob("traces-*.jsonl"))).read_text()
    assert "ali.test@example.com" not in blob and "[email]" in blob        # INV-05
    assert "SELECT" not in blob and "f" * 64 not in blob


def test_no_trace_dir_means_no_files(gold, tmp_path):
    router = ScriptedLLM([_say("done")])
    result = ask("Hi?", gold, router=router, composer=ScriptedLLM([_say("Which product?")]))
    assert result.trace_id and not list(tmp_path.rglob("traces-*.jsonl"))  # trace built, not written


def test_feedback_attaches_to_a_trace_and_is_validated(gold, tmp_path):
    result = _ask(gold, tmp_path)
    record_feedback(tmp_path, result.trace_id, "down", note="Wrong product, email me at a@b.co")
    (fb,) = [json.loads(x) for x in (tmp_path / "feedback.jsonl").read_text().splitlines()]
    assert fb["trace_id"] == result.trace_id and fb["rating"] == "down" and "a@b.co" not in fb["note"]
    with pytest.raises(ValueError):
        record_feedback(tmp_path, result.trace_id, "meh")
    with pytest.raises(ValueError):
        record_feedback(tmp_path, "not-a-trace", "up")


def test_thumbs_down_become_draft_golden_cases(gold, tmp_path):
    good, bad = _ask(gold, tmp_path, question="Best rated?"), _ask(gold, tmp_path, question="Best tablets?")
    record_feedback(tmp_path, good.trace_id, "up")
    record_feedback(tmp_path, bad.trace_id, "down", note="ignored my budget")
    drafts = failures_to_golden(tmp_path)
    assert [d["question"] for d in drafts] == ["Best tablets?"]
    d = drafts[0]
    assert d["id"] == f"f-{bad.trace_id[:8]}" and d["expect"]["kind"] == "TODO" and d["note"] == "ignored my budget"


def test_feedback_report(gold, tmp_path):
    ids = [_ask(gold, tmp_path, question=f"Q{i}?").trace_id for i in range(4)]
    record_feedback(tmp_path, ids[0], "up")
    record_feedback(tmp_path, ids[1], "down")
    rep = feedback_report(tmp_path)
    assert rep["answers"] == 4 and rep["thumbs"] == {"up": 1, "down": 1}
    assert rep["latency_ms"]["p50"] <= rep["latency_ms"]["p95"] and rep["avg_cost_usd"] > 0
    assert rep["blocked_rate"] == 0.0 and rep["retry_rate"] == 0.0


def test_feedback_script(gold, tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("fb", Path(__file__).resolve().parents[1] / "scripts/feedback.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    tid = _ask(gold, tmp_path).trace_id
    mod.main(["--traces", str(tmp_path), "rate", tid, "down", "too vague"])
    out = mod.main(["--traces", str(tmp_path), "report", "--drafts", str(tmp_path / "cand.yaml")])
    assert out["thumbs"]["down"] == 1 and out["drafts_written"] == 1 and (tmp_path / "cand.yaml").exists()
