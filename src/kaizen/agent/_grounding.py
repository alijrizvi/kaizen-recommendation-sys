"""Citation check for review evidence (guardrail rag_groundedness, soft).

Deterministic first: every [r:<chunk_id>] the answer cites must be a chunk that was actually
retrieved, and an answer built on retrieved reviews must cite at least one. An LLM judge for
"does the chunk really support the sentence?" comes later, validated on human labels (4.6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CITE = re.compile(r"\[r:([0-9a-f]{12})\]")


@dataclass
class GroundingResult:
    passed: bool
    cited: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    missing: bool = False

    def feedback(self) -> str:
        parts = []
        if self.unknown:
            parts.append(f"Unknown citations: {', '.join(self.unknown)}; cite only chunk_ids from the evidence.")
        if self.missing:
            parts.append("Claims from reviews must cite their chunk as [r:<chunk_id>].")
        return " ".join(parts)


def check_citations(answer: str, evidence: list[dict]) -> GroundingResult:
    retrieved = {c["chunk_id"] for e in evidence if e.get("ok") for c in e.get("chunks", [])}
    cited = list(dict.fromkeys(CITE.findall(answer)))
    unknown = [c for c in cited if c not in retrieved]
    missing = bool(retrieved) and not cited
    return GroundingResult(passed=not unknown and not missing, cited=cited, unknown=unknown, missing=missing)


def strip_citations(text: str, only: set[str] | None = None) -> str:
    return CITE.sub(lambda m: "" if only is None or m.group(1) in only else m.group(0), text).replace(" .", ".")
