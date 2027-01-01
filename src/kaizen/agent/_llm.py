"""The LLM seam: the agent speaks one neutral format; adapters translate per provider.

Neutral transcript (what the agent builds):
    {"role": "user", "content": str}
    {"role": "assistant", "tool_calls": [ToolCall], "raw": [provider items] | None}
    {"role": "tool", "results": [{"id": str, "content": str}]}
Neutral tool spec: {"name", "description", "input_schema"} (JSON Schema).

Adapters: OpenAILLM (Responses API, default), AnthropicLLM, ScriptedLLM (tests/CI, free).
Keys come from the environment only (OPENAI_API_KEY / ANTHROPIC_API_KEY); never code, chat or logs.
Swapping providers is config (config/agent.yaml), so the agent loop never changes (ADR-005).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class LLMReply:
    text: str | None
    tool_calls: list[ToolCall]
    usage: dict = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0})
    raw: list | None = None                  # provider items to echo back (reasoning/thinking)


class LLM(Protocol):
    def complete(self, *, system: str, messages: list[dict], max_tokens: int,
                 tools: list[dict] | None = None, context: dict | None = None) -> LLMReply: ...


class LLMError(RuntimeError):
    """A provider call failed. The message never includes the provider's own text,
    which can echo parts of the API key (seen in a real 401, 2026-12-22)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def safe_error(provider: str, exc: Exception) -> LLMError:
    status = getattr(exc, "status_code", None)
    hint = " Check that the key is valid for this provider." if status in (401, 403) else ""
    return LLMError(f"{provider} API call failed ({type(exc).__name__}, status {status}).{hint}", status)


def _require_key(var: str) -> None:
    if not os.environ.get(var):
        raise RuntimeError(f"{var} is not set. Export it in your shell or add it as a GitHub Actions "
                           "secret; never paste it into code or chat.")


# --- Scripted (tests) -------------------------------------------------------------------
class ScriptedLLM:
    """Replays replies in order. A reply may be a callable taking the evidence list,
    so a test can write an answer from the real tool results. Records every call."""

    def __init__(self, replies: list[LLMReply | Callable[[list], LLMReply]]):
        self._replies = list(replies)
        self.calls: list[dict] = []

    def complete(self, *, system, messages, max_tokens, tools=None, context=None) -> LLMReply:
        context = context or {}
        self.calls.append({"messages": messages, "feedback": context.get("feedback", "")})
        if not self._replies:
            return LLMReply(text="", tool_calls=[])
        nxt = self._replies.pop(0)
        return nxt(context.get("evidence", [])) if callable(nxt) else nxt


# --- OpenAI (Responses API) -------------------------------------------------------------
def to_openai_tools(specs: list[dict]) -> list[dict]:
    return [{"type": "function", "name": s["name"], "description": s["description"],
             "parameters": s["input_schema"], "strict": False} for s in specs]


def to_openai_input(messages: list[dict]) -> list[dict]:
    items: list[dict] = []
    for m in messages:
        if m["role"] == "user":
            items.append({"role": "user", "content": m["content"]})
        elif m["role"] == "assistant":
            kept = {c.id for c in m["tool_calls"]}
            raw = m.get("raw") or [{"type": "function_call", "call_id": c.id, "name": c.name,
                                    "arguments": json.dumps(c.args)} for c in m["tool_calls"]]
            items.extend(i for i in raw if i["type"] != "function_call" or i["call_id"] in kept)
        elif m["role"] == "tool":
            items.extend({"type": "function_call_output", "call_id": r["id"], "output": r["content"]}
                         for r in m["results"])
    return items


def openai_item(item) -> dict | None:
    """A response output item as an input item: request fields only."""
    if item.type == "function_call":
        return {"type": "function_call", "call_id": item.call_id, "name": item.name, "arguments": item.arguments}
    if item.type == "reasoning":
        return item.model_dump(exclude_none=True, include={"type", "id", "summary", "encrypted_content"})
    return None                                   # assistant text is not needed for the next turn


class OpenAILLM:
    def __init__(self, model: str, api_key: str | None = None):
        if api_key is None:
            _require_key("OPENAI_API_KEY")
        import openai

        self.model = model
        self._client = openai.OpenAI(api_key=api_key, timeout=60)

    def complete(self, *, system, messages, max_tokens, tools=None, context=None) -> LLMReply:
        kwargs: dict[str, Any] = {"model": self.model, "instructions": system,
                                  "input": to_openai_input(messages), "max_output_tokens": max_tokens}
        if tools:
            kwargs["tools"] = to_openai_tools(tools)
        try:
            resp = self._client.responses.create(**kwargs)
        except Exception as exc:                  # provider text may echo key fragments
            raise safe_error("openai", exc) from None
        calls = [ToolCall(i.call_id, i.name, json.loads(i.arguments or "{}"))
                 for i in resp.output if i.type == "function_call"]
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        return LLMReply(resp.output_text or None, calls, usage, raw=[p for i in resp.output if (p := openai_item(i))])


# --- Anthropic --------------------------------------------------------------------------
_ECHO_FIELDS = {"text": ("text",), "tool_use": ("id", "name", "input"),
                "thinking": ("thinking", "signature"), "redacted_thinking": ("data",)}


def to_param(block) -> dict | None:
    """A response block as a request block: whitelisted fields only (response-only extras are dropped)."""
    fields = _ECHO_FIELDS.get(getattr(block, "type", None))
    if fields is None:
        return None
    return {"type": block.type, **{f: getattr(block, f) for f in fields}}


def to_anthropic_messages(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["content"]})
        elif m["role"] == "assistant":
            kept = {c.id for c in m["tool_calls"]}
            raw = m.get("raw") or [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.args}
                                   for c in m["tool_calls"]]
            out.append({"role": "assistant", "content": [b for b in raw if b["type"] != "tool_use" or b["id"] in kept]})
        elif m["role"] == "tool":
            out.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": r["id"],
                                                     "content": r["content"]} for r in m["results"]]})
    return out


class AnthropicLLM:
    def __init__(self, model: str, api_key: str | None = None):
        if api_key is None:
            _require_key("ANTHROPIC_API_KEY")
        import anthropic

        self.model = model
        self._client = anthropic.Anthropic(api_key=api_key, timeout=60)

    def complete(self, *, system, messages, max_tokens, tools=None, context=None) -> LLMReply:
        kwargs: dict[str, Any] = {"model": self.model, "system": system,
                                  "messages": to_anthropic_messages(messages), "max_tokens": max_tokens}
        if tools:
            kwargs["tools"] = tools
        try:
            resp = self._client.messages.create(**kwargs)
        except Exception as exc:
            raise safe_error("anthropic", exc) from None
        text = "".join(b.text for b in resp.content if b.type == "text") or None
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in resp.content if b.type == "tool_use"]
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        return LLMReply(text, calls, usage, raw=[p for b in resp.content if (p := to_param(b))])


_PROVIDERS = {"openai": OpenAILLM, "anthropic": AnthropicLLM}


def make_llm(provider: str, model: str, api_key: str | None = None) -> LLM:
    """``api_key`` is a visitor's own key for one request; None means the owner's key from the environment."""
    if provider not in _PROVIDERS:
        raise ValueError(f"Unknown provider {provider!r}; choose one of {sorted(_PROVIDERS)}.")
    return _PROVIDERS[provider](model, api_key)
