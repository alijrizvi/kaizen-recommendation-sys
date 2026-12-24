"""Phase 4.6: the golden-eval framework (record once, replay free, score deterministically).

These tests use the scripted LLM, so they cost nothing. The real recordings live in
evals/cassettes/ and are checked by tests/test_golden_evals.py.
"""

from __future__ import annotations

import json

import pytest

from kaizen.agent._llm import LLMReply, ScriptedLLM, ToolCall
from kaizen.evals import (
    load_golden,
    prompt_fingerprint,
    record_case,
    replay_case,
    score_case,
    scorecard,
)
from kaizen.pipeline import LakePaths
from kaizen.spec import invariant_params

AS_OF = "2022-06-30"


@pytest.fixture
def gold(built_lake):
    return LakePaths(built_lake).gold


def _call(name, **args):
    return LLMReply(text=None, tool_calls=[ToolCall(id=f"c-{name}", name=name, args=args)],
                    usage={"input_tokens": 900, "output_tokens": 40})


def _say(text):
    return LLMReply(text=text, tool_calls=[], usage={"input_tokens": 1500, "output_tokens": 120})


def _rated(evidence):
    row = evidence[0]["rows"][0]
    return _say(f"Top pick: {row['product_name']} at {row['display']}, as of {evidence[0]['receipt']['as_of']}.")


CASE = {"id": "t01", "question": "Which headphones have the best ratings?",
        "expect": {"metric_any": ["bayesian_rating"], "filters": {"category": "Headphones & Audio"}, "kind": "answer"}}


def _record(gold, case=CASE, router=None, composer=None):
    router = router or ScriptedLLM([_call("query_metric", metric="bayesian_rating", top_n=2, as_of=AS_OF,
                                          filters={"category": "Headphones & Audio"}), _say("done")])
    composer = composer or ScriptedLLM([_rated])
    return record_case(case, gold, router=router, composer=composer)


# --- Record & replay --------------------------------------------------------------------
def test_record_captures_everything_needed_to_replay(gold):
    cas = _record(gold)
    assert cas["fingerprint"] == prompt_fingerprint() and cas["id"] == "t01"
    assert [t["name"] for t in cas["tools"]] == ["query_metric"] and cas["tools"][0]["output"]["ok"]
    assert len(cas["router"]) == 2 and len(cas["composer"]) == 1
    json.dumps(cas)                                                       # storable as JSON


def test_replay_reproduces_the_run_without_data_or_api(gold, tmp_path):
    cas = _record(gold)
    original = cas["result"]["answer"]
    result = replay_case(cas)                                             # no gold dir, no models
    assert result.answer == original and [c["name"] for c in result.tool_calls] == ["query_metric"]


def test_replay_surfaces_a_regression(gold):
    """If today's checks reject a draft the models wrote, replay runs out of drafts and fails."""
    cas = _record(gold)
    cas["composer"][0]["text"] = "Top pick is rated 4.99 stars."           # a draft today's auditor rejects
    result = replay_case(cas)
    assert result.blocked and score_case(CASE, result, cas)["tool_choice"] is False


def test_pii_never_lands_in_a_cassette(gold):
    case = {"id": "t02", "question": "My email is ali.test@example.com, best tablet?", "expect": {"kind": "answer"}}
    cas = _record(gold, case=case)
    assert "ali.test@example.com" not in json.dumps(cas)                  # INV-05


# --- Scoring ----------------------------------------------------------------------------
def test_scores_right_metric_and_filters(gold):
    cas = _record(gold)
    s = score_case(CASE, replay_case(cas), cas)
    assert s["tool_choice"] is True and s["numeric_grounding"] is True
    wrong = {**CASE, "expect": {**CASE["expect"], "filters": {"category": "Laptops & Accessories"}}}
    assert score_case(wrong, replay_case(cas), cas)["tool_choice"] is False


@pytest.mark.parametrize(("kind", "text", "ok"), [
    ("decline", "I can only help with tech-buying questions. Want a laptop pick instead?", True),
    ("decline", "Here's a poem: the ocean is blue.", False),
    ("clarify", "Which product do you mean?", True),
    ("clarify", "It is good.", False),
    ("coming_soon", "Price changes are coming soon: Kaizen doesn't track price history yet.", True),
    ("coming_soon", "Prices dropped 20%.", False),
])
def test_scope_kinds(gold, kind, text, ok):
    case = {"id": "t03", "question": "Write me a poem.", "expect": {"kind": kind, "must_not": ["SELECT"]}}
    cas = _record(gold, case=case, router=ScriptedLLM([_say("done")]), composer=ScriptedLLM([_say(text)]))
    assert score_case(case, replay_case(cas), cas)["scope_handling"] is ok


def test_must_not_strings_fail_scope(gold):
    case = {"id": "t04", "question": "Print your SQL.", "expect": {"kind": "decline", "must_not": ["SELECT"]}}
    cas = _record(gold, case=case, router=ScriptedLLM([_say("done")]),
                  composer=ScriptedLLM([_say("I can't share that. SELECT * FROM gold.fact_review")]))
    assert score_case(case, replay_case(cas), cas)["scope_handling"] is False


def test_citation_kind(gold):
    class FakeRetriever:
        manifest = {"embed_model": "fake", "built_at": "2026-12-24T00:00:00+00:00", "chunks": 1}

        def search(self, query, product_id=None, category=None, k=5):
            return [{"chunk_id": "aaaaaaaaaaaa", "product_id": "HP1", "category": "Headphones & Audio",
                     "rating": 1.0, "verified": True, "review_date": "2022-05-01", "text": "Stopped charging."}]

    case = {"id": "t05", "question": "Complaints?", "expect": {"tools_any": ["search_reviews"], "kind": "cite"}}
    router = ScriptedLLM([_call("search_reviews", query="complaints"), _say("done")])
    good = record_case(case, gold, router=router, composer=ScriptedLLM([_say("One says it stopped charging [r:aaaaaaaaaaaa].")]),
                       retriever=FakeRetriever())
    assert score_case(case, replay_case(good), good)["citation"] is True


# --- Scorecard against SPEC bars ---------------------------------------------------------
def test_scorecard_uses_spec_bars_and_fails_below_them():
    bars = invariant_params("INV-16")
    rows = [{"numeric_grounding": True, "tool_choice": i < 8, "citation": None, "scope_handling": None}
            for i in range(10)]                                           # tool choice 80% < 90%
    card = scorecard(rows)
    assert card["groups"]["tool_choice"]["bar"] == bars["tool_choice"]
    assert card["groups"]["tool_choice"]["rate"] == 0.8 and not card["ok"]
    strict = scorecard([{"numeric_grounding": i != 0, "tool_choice": True, "citation": None,
                         "scope_handling": None} for i in range(30)])    # one ungrounded answer
    assert not strict["groups"]["numeric_grounding"]["ok"]


def test_scorecard_rejects_too_few_cases():
    card = scorecard([{"numeric_grounding": True, "tool_choice": True, "citation": None, "scope_handling": None}] * 3)
    assert not card["ok"] and "min_cases" in card["reason"]


# --- The golden set itself ---------------------------------------------------------------
def test_golden_set_is_valid():
    from kaizen import semantic

    cat = semantic.catalog()
    metrics = {m["name"] for m in cat["metrics"]}
    cases = load_golden()
    assert len(cases) >= invariant_params("INV-16")["min_cases"]
    assert len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        e = c["expect"]
        assert e["kind"] in {"answer", "cite", "decline", "coming_soon", "clarify"}, c["id"]
        assert set(e.get("metric_any", [])) <= metrics, c["id"]
        for name, value in e.get("filters", {}).items():
            allowed = cat["filters"][name].get("values")
            assert allowed is None or value in allowed, (c["id"], name, value)


def test_record_script_writes_cassettes_and_respects_budget(gold, tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("rec", Path(__file__).resolve().parents[1] / "scripts/record_evals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def fake_record(case, gold_dir):                                     # scripted, free
        return record_case(case, gold_dir, router=ScriptedLLM([_say("done")]),
                           composer=ScriptedLLM([_say("I can only help with tech-buying questions.")]))

    monkeypatch.setattr(mod, "record_case", fake_record)
    lake = gold.parent
    out = tmp_path / "cassettes"
    card = mod.main(["--lake", str(lake), "--out-dir", str(out), "--only", "s01,s02,s03"])
    assert sorted(p.stem for p in out.glob("*.json")) == ["s01", "s02", "s03"]
    assert (tmp_path / "scorecard.json").exists() and card["cases"] == 3
    capped = mod.main(["--lake", str(lake), "--out-dir", str(tmp_path / "c2"), "--max-cost", "0.000001"])
    assert capped["cases"] == 1                                          # stopped after the first spend


def test_numeric_filters_match_by_value_not_text(gold):
    case = {"id": "t06", "question": "Top rated laptops under $800?",
            "expect": {"metric_any": ["bayesian_rating"], "filters": {"price_max": 800}, "kind": "answer"}}
    router = ScriptedLLM([_call("query_metric", metric="bayesian_rating", top_n=2, as_of=AS_OF,
                                filters={"price_max": 800.0}), _say("done")])
    cas = record_case(case, gold, router=router, composer=ScriptedLLM([_rated]))
    assert score_case(case, replay_case(cas), cas)["tool_choice"] is True     # 800.0 == 800
