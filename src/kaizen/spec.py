"""Read thresholds from docs/SPEC.yaml, the single source of business rules (ADR-007, ADR-012)."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import yaml

SPEC_PATH = Path(__file__).resolve().parents[2] / "docs" / "SPEC.yaml"


@cache
def _invariants() -> dict[str, dict]:
    spec = yaml.safe_load(SPEC_PATH.read_text())
    return {inv["id"]: inv for inv in spec["invariants"]}


def invariant_params(inv_id: str) -> dict:
    """Return the ``params`` of one SPEC invariant, e.g. ``invariant_params("INV-12")``."""
    return dict(_invariants()[inv_id].get("params") or {})
