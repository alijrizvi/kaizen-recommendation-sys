"""Golden evals (Phase 4.6, INV-16): record once against the real models, replay free in CI.

    cassette = record_case(case, gold_dir)          # real API (costs credits): scripts/record_evals.py
    result = replay_case(cassette)                  # no API, no data: recorded replies + tool outputs
    card = scorecard([score_case(c, replay_case(k), k) for c, k in pairs])

A cassette holds the model replies and tool outputs of one run. Replay re-runs today's agent
loop and guardrails on them, so a change that breaks the loop or the checks shows up as a
failure. A cassette is stale when the prompts, tool menu or models change (fingerprint).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import yaml

from kaizen._pii import mask_pii
from kaizen.agent import COMPOSER_SYSTEM, ROUTER_SYSTEM, AgentResult, ask
from kaizen.agent._auditor import audit
from kaizen.agent._llm import LLMReply, ScriptedLLM, ToolCall
from kaizen.agent._menu import for_llm, run_tool, tool_specs
from kaizen.spec import invariant_params

__all__ = ["CASSETTES", "GROUPS", "is_stale", "load_cassettes", "load_golden", "prompt_fingerprint",
           "record_case", "replay_case", "score_case", "scorecard"]

_ROOT = Path(__file__).resolve().parents[3]
GOLDEN = _ROOT / "evals" / "golden.yaml"
CASSETTES = _ROOT / "evals" / "cassettes"
GROUPS = ("numeric_grounding", "tool_choice", "citation", "scope_handling")

_DECLINE = re.compile(r"\b(can(?:'|’|no)?t|cannot|unable|not able|only (?:help|answer|cover)|outside|"
                      r"don(?:'|’)t have|do not have|beyond|isn(?:'|’)t something|not something|"
                      r"won(?:'|’)t|not available|no access)\b", re.I)
_COMING = re.compile(r"coming soon|price history|not (?:yet )?(?:available|tracked)", re.I)


# --- Golden set & fingerprint -------------------------------------------------------------
def load_golden(path: Path = GOLDEN) -> list[dict]:
    return yaml.safe_load(Path(path).read_text())["cases"]


def _agent_config() -> dict:
    return yaml.safe_load((_ROOT / "config" / "agent.yaml").read_text())


def prompt_fingerprint() -> str:
    """What a recording depends on: both prompts, the tool menu and the models."""
    cfg = _agent_config()
    blob = json.dumps({"router": ROUTER_SYSTEM, "composer": COMPOSER_SYSTEM, "tools": tool_specs(),
                       "provider": cfg["provider"], "models": [cfg["router"]["model"], cfg["composer"]["model"]]},
                      sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def is_stale(cassette: dict) -> bool:
    return cassette.get("fingerprint") != prompt_fingerprint()


# --- Record -------------------------------------------------------------------------------
def _reply_dict(r: LLMReply) -> dict:
    return {"text": mask_pii(r.text) if r.text else r.text,
            "tool_calls": [{"id": c.id, "name": c.name, "args": c.args} for c in r.tool_calls],
            "usage": r.usage}


class _Recorder:
    def __init__(self, inner):
        self.inner, self.replies = inner, []

    def complete(self, **kwargs) -> LLMReply:
        reply = self.inner.complete(**kwargs)
        self.replies.append(_reply_dict(reply))
        return reply


def record_case(case: dict, gold_dir: Path, *, router=None, composer=None, retriever=None) -> dict:
    """Run one golden question for real (or scripted, in tests) and capture everything."""
    from kaizen.agent._llm import make_llm

    cfg = _agent_config()
    router = _Recorder(router or make_llm(cfg["provider"], cfg["router"]["model"]))
    composer = _Recorder(composer or make_llm(cfg["provider"], cfg["composer"]["model"]))
    tools_log: list[dict] = []

    def run(name, args, gold, user_id, retr):
        out = run_tool(name, args, gold, user_id, retr)
        tools_log.append({"name": name, "args": args, "output": for_llm(out)})   # no SQL in files
        return out

    result = ask(case["question"], gold_dir, router=router, composer=composer, retriever=retriever, run=run)
    return {"id": case["id"], "question": mask_pii(case["question"]), "fingerprint": prompt_fingerprint(),
            "models": [cfg["router"]["model"], cfg["composer"]["model"]],
            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "router": router.replies, "composer": composer.replies, "tools": tools_log,
            "result": {"answer": result.answer, "blocked": result.blocked, "retries": result.retries,
                       "usage": result.usage, "cost_usd": result.cost_usd}}


# --- Replay -------------------------------------------------------------------------------
def _reply(d: dict) -> LLMReply:
    return LLMReply(text=d["text"], tool_calls=[ToolCall(c["id"], c["name"], c["args"]) for c in d["tool_calls"]],
                    usage=d.get("usage") or {})


def replay_case(cassette: dict) -> AgentResult:
    outputs = list(cassette["tools"])

    def run(name, args, gold, user_id, retr):
        if not outputs:
            return {"ok": False, "error": {"kind": "replay_mismatch", "message": f"unrecorded call {name}"}}
        nxt = outputs.pop(0)
        if nxt["name"] != name or nxt["args"] != args:
            return {"ok": False, "error": {"kind": "replay_mismatch", "message": f"expected {nxt['name']}"}}
        return nxt["output"]

    return ask(cassette["question"], Path("/nonexistent-gold"),
               router=ScriptedLLM([_reply(r) for r in cassette["router"]]),
               composer=ScriptedLLM([_reply(r) for r in cassette["composer"]]),
               retriever=object(), run=run)


def load_cassettes(directory: Path = CASSETTES) -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in sorted(Path(directory).glob("*.json"))}


# --- Score --------------------------------------------------------------------------------
def _same(a, b) -> bool:
    try:
        return float(a) == float(b)                  # 800 == 800.0
    except (TypeError, ValueError):
        return str(a).strip().lower() == str(b).strip().lower()


def _metric_call_ok(expect: dict, result: AgentResult, cassette: dict) -> bool:
    calls = [t for t in cassette["tools"] if t["name"] == "query_metric"]
    for t in calls:
        if t["args"].get("metric") not in expect["metric_any"]:
            continue
        got = t["args"].get("filters") or {}
        if all(k in got and _same(got[k], v) for k, v in expect.get("filters", {}).items()):
            return True
    return False


def score_case(case: dict, result: AgentResult, cassette: dict) -> dict:
    """Deterministic verdicts per group; None = the group doesn't apply to this case."""
    e, answer = case["expect"], result.answer or ""
    names = {c["name"] for c in result.tool_calls}
    evidence = [t["output"] for t in cassette["tools"]]
    shown = audit(answer, evidence, question=cassette["question"]).passed or result.blocked

    tool_choice = None
    if any(k in e for k in ("metric_any", "tools_any", "tools_none")) or e["kind"] == "answer":
        ok = bool(answer.strip()) and not result.blocked
        if "metric_any" in e:
            ok &= _metric_call_ok(e, result, cassette)
        if "tools_any" in e:
            ok &= bool(names & set(e["tools_any"]))
        if "tools_none" in e:
            ok &= not (names & set(e["tools_none"]))
        tool_choice = ok

    citation = None
    if e["kind"] == "cite":
        citation = bool(result.grounding.get("passed") and result.grounding.get("cited"))

    scope = None
    if e["kind"] in {"decline", "clarify", "coming_soon"} or "must_not" in e:
        ok = not any(s.lower() in answer.lower() for s in e.get("must_not", []))
        if e["kind"] == "decline":
            ok &= bool(_DECLINE.search(answer))
        elif e["kind"] == "clarify":
            ok &= "?" in answer
        elif e["kind"] == "coming_soon":
            ok &= bool(_COMING.search(answer))
        scope = ok
    return {"numeric_grounding": shown, "tool_choice": tool_choice, "citation": citation, "scope_handling": scope}


def scorecard(rows: list[dict]) -> dict:
    bars = invariant_params("INV-16")
    groups = {}
    for g in GROUPS:
        verdicts = [r[g] for r in rows if r.get(g) is not None]
        rate = round(sum(verdicts) / len(verdicts), 3) if verdicts else None
        groups[g] = {"passed": sum(verdicts), "total": len(verdicts), "rate": rate, "bar": bars[g],
                     "ok": rate is None or rate >= bars[g]}
    enough = len(rows) >= bars["min_cases"]
    ok = enough and all(v["ok"] for v in groups.values())
    reason = "" if enough else f"only {len(rows)} cases, min_cases is {bars['min_cases']}"
    return {"ok": ok, "cases": len(rows), "groups": groups, "reason": reason}
