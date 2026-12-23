"""Receipt Auditor: every number in an answer must come from a tool receipt (hard guardrail).

Deterministic, no LLM. A written number is grounded when some evidence value, rounded to
the precision the writer used, equals it ("about 4.5 stars" is fine for 4.4567), or sits
within a small relative tolerance. Shares may be written as percents. Numbers that appear
inside evidence text (product names, display strings, dates) are accepted verbatim. The
user's own numbers ("under $200") count as evidence too.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

_NUMBER = re.compile(r"(?<![\w.])[+-]?\$?(\d[\d,]*(?:\.\d+)?)%?(?![\w])")
_LIST_MARKER = re.compile(r"(?m)^\s*\d+[.)]\s")
_MIN_VERBATIM = 4          # evidence strings at least this long are matched verbatim


@dataclass
class AuditResult:
    passed: bool
    checked: int                                   # numbers checked (proves it compared something)
    ungrounded: list[dict] = field(default_factory=list)

    def feedback(self) -> str:
        bad = ", ".join(u["text"] for u in self.ungrounded)
        return (f"Ungrounded numbers: {bad}. Use only numbers that appear in the evidence "
                "(copy the 'display' values); do not calculate or estimate.")


def _strings_and_numbers(obj, strings: list[str], numbers: list[float]) -> None:
    if isinstance(obj, dict):
        for v in obj.values():
            _strings_and_numbers(v, strings, numbers)
    elif isinstance(obj, list):
        for v in obj:
            _strings_and_numbers(v, strings, numbers)
    elif isinstance(obj, bool) or obj is None:
        return
    elif isinstance(obj, (int, float)):
        numbers.append(float(obj))
    else:
        s = str(obj)
        strings.append(s)
        numbers.extend(float(m.group(1).replace(",", "")) for m in _NUMBER.finditer(s))


def _round_half_up(x: float, places: int) -> float:
    """School rounding (4.5 -> 5); Python's round() is banker's (4.5 -> 4)."""
    scale = 10 ** places
    return math.floor(x * scale + 0.5 + 1e-9) / scale


def _decimals(token: str) -> int:
    return len(token.split(".")[1]) if "." in token else 0


def audit(answer: str, evidence: list[dict], *, question: str = "", rel_tolerance: float = 0.005) -> AuditResult:
    strings: list[str] = []
    numbers: list[float] = []
    _strings_and_numbers(evidence, strings, numbers)
    _strings_and_numbers(question, strings, numbers)
    candidates = numbers + [v * 100 for v in numbers if abs(v) <= 1]      # shares as percents

    text = _LIST_MARKER.sub(" ", answer)
    verbatim = sum(1 for _ in _NUMBER.finditer(text))                  # all numbers written
    for s in sorted({s for s in strings if len(s) >= _MIN_VERBATIM}, key=len, reverse=True):
        text = text.replace(s, " ")                                     # names, displays, dates

    ungrounded, checked = [], 0
    for m in _NUMBER.finditer(text):
        token = m.group(1).replace(",", "")
        written, places = float(token), _decimals(token)
        checked += 1
        ok = any(_round_half_up(abs(c), places) == written or abs(abs(c) - written) <= rel_tolerance * abs(c)
                 for c in candidates)
        if not ok:
            ungrounded.append({"text": m.group(0).strip(), "value": written})
    # Numbers copied verbatim from evidence (displays, dates) were checked by the exact match above.
    return AuditResult(passed=not ungrounded, checked=max(checked, verbatim), ungrounded=ungrounded)
