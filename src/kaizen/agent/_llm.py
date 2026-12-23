"""The LLM seam: one small interface, two implementations.

- AnthropicLLM: the real Claude API (needs ANTHROPIC_API_KEY; never hard-code or log it).
- ScriptedLLM: replays fixed replies so tests and CI are free and deterministic.
The agent only sees `complete(...) -> LLMReply`, so swapping providers touches one file.
"""

from __future__ import annotations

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
    raw_content: list | None = None          # provider blocks to echo back (e.g. thinking)


class LLM(Protocol):
    def complete(self, *, system: str, messages: list[dict], max_tokens: int,
                 tools: list[dict] | None = None, context: dict | None = None) -> LLMReply: ...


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


class AnthropicLLM:
    def __init__(self, model: str):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY is not set. Add it as an environment variable or "
                               "GitHub Actions secret; never paste it into code or chat.")
        import anthropic

        self.model = model
        self._client = anthropic.Anthropic()

    def complete(self, *, system, messages, max_tokens, tools=None, context=None) -> LLMReply:
        kwargs: dict[str, Any] = {"model": self.model, "system": system, "messages": messages,
                                  "max_tokens": max_tokens}
        if tools:
            kwargs["tools"] = tools
        resp = self._client.messages.create(**kwargs)
        text = "".join(b.text for b in resp.content if b.type == "text") or None
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in resp.content if b.type == "tool_use"]
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        return LLMReply(text, calls, usage, raw_content=[p for b in resp.content if (p := to_param(b))])


_ECHO_FIELDS = {"text": ("text",), "tool_use": ("id", "name", "input"),
                "thinking": ("thinking", "signature"), "redacted_thinking": ("data",)}


def to_param(block) -> dict | None:
    """A response block as a request block: whitelisted fields only (response-only extras are dropped)."""
    fields = _ECHO_FIELDS.get(getattr(block, "type", None))
    if fields is None:
        return None
    return {"type": block.type, **{f: getattr(block, f) for f in fields}}
