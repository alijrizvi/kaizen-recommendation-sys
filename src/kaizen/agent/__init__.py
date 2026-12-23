"""Kaizen's agentic analytics copilot (Phase 4.4): one router agent + a Receipt Auditor.

    result = ask("Which laptops have the best ratings?", gold_dir)

Flow: mask PII -> router (cheap tier) calls read-only tools, capped -> composer (strong
tier) writes from the evidence only -> Receipt Auditor checks every number -> retry with
feedback -> if still ungrounded, block and show the verified rows instead.
The LLM never calculates; SQL and Python compute every number (CLAUDE.md rule 2).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from kaizen.agent._auditor import AuditResult, audit
from kaizen.agent._llm import LLM, make_llm
from kaizen.agent._menu import as_json, for_llm, run_tool, tool_specs

__all__ = ["COMPOSER_SYSTEM", "AgentResult", "ask", "mask_pii"]

_ROOT = Path(__file__).resolve().parents[3]

ROUTER_SYSTEM = (
    "You are Kaizen's router. Kaizen helps people decide whether to Buy, Wait or Skip a tech product. "
    "Call tools to gather evidence for the user's question; numbers must come from query_metric. "
    "Call list_metrics if unsure which metric fits. If a tool returns ok=false, don't guess: stop calling tools. "
    "When you have enough evidence, reply with the single word: done."
)
COMPOSER_SYSTEM = (
    "You are Kaizen, a tech-buying copilot. Answer in 2-5 short sentences using ONLY the evidence given. "
    "Copy numbers exactly as their 'display' strings show them; never calculate, convert or estimate. "
    "If evidence says coming_soon, say the feature is coming soon. If evidence is missing or an error, "
    "say what you couldn't find and ask one clarifying question. Kaizen's data is a snapshot and its as_of "
    "date is 'now': mention that date with numbers, but never call the data outdated or ask to use it."
)

_PII = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[ssn]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[card]"),
    (re.compile(r"(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b"), "[phone]"),
]


def mask_pii(text: str) -> str:
    """Hard input guardrail (INV-05): mask before any text leaves for a model provider."""
    for pattern, label in _PII:
        text = pattern.sub(label, text)
    return text


@dataclass
class AgentResult:
    answer: str
    blocked: bool
    retries: int
    audit: AuditResult
    tool_calls: list[dict]
    receipts: list[dict]
    usage: dict
    cost_usd: float
    config: dict = field(repr=False, default_factory=dict)


def _load_config() -> dict:
    cfg = yaml.safe_load((_ROOT / "config" / "agent.yaml").read_text())
    rails = yaml.safe_load((_ROOT / "config" / "guardrails.yaml").read_text())
    rule = next(r for r in rails["output"] if r["name"] == "numeric_claims_match_receipts")
    cfg.update(rule["params"])
    return cfg


def _fallback(evidence: list[dict], rows: int) -> str:
    lines = ["I couldn't verify every number in my draft, so here are the figures straight from Kaizen's data:"]
    for result in evidence:
        for row in result.get("rows", [])[:rows] if result.get("ok") else []:
            name = row.get("product_name") or row.get("category") or row.get("product_id", "")
            if row.get("display"):
                lines.append(f"- {name}: {row['display']}")
    return "\n".join(lines) if len(lines) > 1 else "I couldn't verify the numbers for this answer, so I'm not showing it."


def ask(question: str, gold_dir: Path, *, router: LLM | None = None, composer: LLM | None = None,
        user_id: str | None = None) -> AgentResult:
    cfg = _load_config()
    router = router or make_llm(cfg["provider"], cfg["router"]["model"])
    composer = composer or make_llm(cfg["provider"], cfg["composer"]["model"])
    question = mask_pii(question)
    spent = {"router": [0, 0], "composer": [0, 0]}

    def track(tier: str, reply) -> None:
        spent[tier][0] += reply.usage.get("input_tokens", 0)
        spent[tier][1] += reply.usage.get("output_tokens", 0)

    # 1) Router: pick tools from the strict menu, capped.
    messages: list[dict] = [{"role": "user", "content": question}]
    evidence, calls, specs = [], [], tool_specs()
    while len(calls) < cfg["max_tool_calls"]:
        reply = router.complete(system=ROUTER_SYSTEM, messages=messages, tools=specs,
                                max_tokens=cfg["router"]["max_tokens"])
        track("router", reply)
        if not reply.tool_calls:
            break
        wanted = reply.tool_calls[: cfg["max_tool_calls"] - len(calls)]
        messages.append({"role": "assistant", "tool_calls": wanted, "raw": reply.raw})
        results = []
        for c in wanted:
            out = run_tool(c.name, c.args, Path(gold_dir), user_id)
            evidence.append(out)
            calls.append({"name": c.name, "args": c.args,
                          "result_kind": "ok" if out.get("ok") else out["error"]["kind"]})
            results.append({"id": c.id, "content": as_json(out)})
        messages.append({"role": "tool", "results": results})

    # 2) Composer writes from evidence only; 3) the auditor checks every number.
    shown = [for_llm(e) for e in evidence]
    feedback, retries, answer, result = "", 0, "", None
    for attempt in range(cfg["max_retries"] + 1):
        prompt = f"Question: {question}\n\nEvidence (JSON):\n{json.dumps(shown, default=str)}"
        if feedback:
            prompt += f"\n\nYour previous draft failed the number check. {feedback}"
        reply = composer.complete(system=COMPOSER_SYSTEM, messages=[{"role": "user", "content": prompt}],
                                  max_tokens=cfg["composer"]["max_tokens"],
                                  context={"evidence": shown, "feedback": feedback})
        track("composer", reply)
        answer = reply.text or ""
        result = audit(answer, shown, question=question, rel_tolerance=cfg["rel_tolerance"])
        if not answer.strip():                   # an empty draft has no bad numbers, but it's no answer
            result = AuditResult(passed=False, checked=0, ungrounded=[{"text": "(empty answer)", "value": None}])
        if result.passed:
            break
        feedback, retries = result.feedback(), attempt + 1
    blocked = not result.passed
    if blocked:
        retries = cfg["max_retries"]
        answer = _fallback(evidence, cfg["fallback_rows"])

    usage = {"input_tokens": sum(v[0] for v in spent.values()), "output_tokens": sum(v[1] for v in spent.values())}
    cost = sum((spent[t][0] * cfg[t]["price_per_mtok"]["input"] + spent[t][1] * cfg[t]["price_per_mtok"]["output"]) / 1e6
               for t in spent)
    receipts = [e["receipt"] for e in evidence if e.get("ok") and "receipt" in e]
    return AgentResult(answer=mask_pii(answer), blocked=blocked, retries=retries, audit=result, tool_calls=calls,
                       receipts=receipts, usage=usage, cost_usd=round(cost, 6), config=cfg)
