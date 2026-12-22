"""Semantic layer (Phase 4.1, ADR-008): every number the copilot shows comes from here.

Public interface:
- ``catalog()``: the menu: metrics (description, decision, unit, synonyms, status) and filters.
- ``query_metric(gold_dir, metric, filters, as_of, top_n, order)``: compile the governed
  definition into bound, row-limited SQL on read-only Gold views; returns rows + a receipt
  (SQL, params, definition version, digest) that the Receipt Auditor checks later.

Errors: ``InvalidRequestError`` (unknown metric/filter/value: ask, don't guess) and
``ComingSoonError`` (defined, but its data doesn't exist yet: say so, never estimate).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from kaizen.semantic._compiler import ComingSoonError, InvalidRequestError, MetricResult, run_metric
from kaizen.semantic._model import load_model

__all__ = ["ComingSoonError", "InvalidRequestError", "MetricResult", "catalog", "query_metric"]


def catalog() -> dict:
    model = load_model()
    return {
        "version": model.version,
        "default_as_of": model.default_as_of,
        "max_rows": model.max_rows,
        "metrics": [
            {
                "name": m.name,
                "description": m.raw["description"],
                "decision": m.raw["decision"],
                "unit": m.unit,
                "grain": m.grain,
                "synonyms": m.raw["synonyms"],
                "caveat": m.raw["caveat"],
                "status": m.status,
                "allowed_filters": model.allowed_filters(m),
            }
            for m in model.metrics.values()
        ],
        "filters": {
            d.name: {"type": d.type, **({"values": list(d.values)} if d.values else {})}
            for d in model.dimensions.values()
        },
    }


def query_metric(
    gold_dir: Path,
    metric: str,
    filters: dict | None = None,
    as_of: date | None = None,
    top_n: int = 10,
    order: str = "desc",
) -> MetricResult:
    model = load_model()
    as_of = as_of or date.fromisoformat(model.default_as_of)
    return run_metric(model, Path(gold_dir), metric, filters, as_of, top_n, order)
