"""INV-02 model promotion gate: a weaker model never replaces the champion (Phase 5.5)."""

from __future__ import annotations

import math

# The model that serves is the forest re-ranker when it trained, otherwise kNN (score_users' fallback).
_SERVING_ORDER = ("rf_reranker", "item_knn")
_EPS = 1e-9   # "more than 10%": a drop of exactly 10% (up to float noise) is allowed


def served_metrics(eval_report: dict) -> dict:
    """The served model's name and its scores, from an ``evaluate_models`` report."""
    for name in _SERVING_ORDER:
        scores = eval_report.get(name) or {}
        if "ndcg@5" in scores:
            return {"model": name, "metrics": {k: v for k, v in scores.items() if isinstance(v, (int, float))}}
    return {"model": None, "metrics": {}}


def _number(x) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not math.isnan(x) else None


def promotion_decision(candidate: dict, champion: dict | None, params: dict) -> dict:
    """Promote, or hold the champion. Missing numbers block: a check that can't fail on nothing isn't one."""
    tracked, max_drop = params["tracked_metrics"], params["max_relative_drop"]
    values = {m: _number(candidate.get("metrics", {}).get(m)) for m in tracked}
    if any(v is None for v in values.values()):
        missing = [m for m, v in values.items() if v is None]
        return {"promote": False, "reason": "metric_missing", "violations": missing, "drops": {}}
    if not champion:
        return {"promote": True, "reason": "first_champion", "violations": [], "drops": {}}
    drops, violations = {}, []
    for m in tracked:
        old = _number(champion.get("metrics", {}).get(m))
        if not old:                       # champion had 0 or no value: nothing to drop from
            continue
        drops[m] = round((old - values[m]) / old, 6)
        if drops[m] > max_drop + _EPS:
            violations.append(m)
    if violations:
        return {"promote": False, "reason": "metric_drop", "violations": violations, "drops": drops}
    return {"promote": True, "reason": "no_drop_beyond_limit", "violations": [], "drops": drops}
