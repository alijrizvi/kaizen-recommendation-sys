"""The strict menu: tool schemas the router may call, and how each call is run.

Schemas come from the same Pydantic models the tools validate with, and the metric
name is an enum from the semantic catalog, so the model can only pick real options.
The user's identity is injected from the session, never chosen by the model.
"""

from __future__ import annotations

import json
from pathlib import Path

from kaizen import semantic, tools
from kaizen.tools import MetricRequest, ProductRef, ProductSearch, ReviewSearch

_HIDDEN = ("sql", "params")          # receipts keep these; the LLM doesn't need them (tokens)


def _schema(model, **overrides) -> dict:
    schema = model.model_json_schema()
    schema["additionalProperties"] = False
    for name, extra in overrides.items():
        merged = {**schema["properties"][name], **extra}
        schema["properties"][name] = {k: v for k, v in merged.items() if v is not None or k == "default"}
    return schema


def tool_specs() -> list[dict]:
    cat = semantic.catalog()
    names = [m["name"] for m in cat["metrics"]]
    categories = cat["filters"]["category"]["values"]
    return [
        {"name": "list_metrics", "description": "The metric menu: names, decisions, units, statuses and allowed filters.",
         "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
        {"name": "query_metric", "description": "A governed number (ranked rows with 'display' strings) plus its receipt. "
         "Use this for every number. Filters must be dimensions listed by list_metrics.",
         "input_schema": _schema(MetricRequest, metric={"enum": names})},
        {"name": "find_products", "description": "Find products by name; returns product_ids for other tools.",
         "input_schema": _schema(ProductSearch)},
        {"name": "search_reviews", "description": "What reviewers say about a product or category (hybrid search "
         "over review text). Returns quotable chunks with chunk_id; opinions, not numbers.",
         "input_schema": _schema(ReviewSearch, category={"enum": categories, "anyOf": None, "type": "string"})},
        {"name": "anomaly_status", "description": "Is this product flagged as suspicious, and why (plain English)?",
         "input_schema": _schema(ProductRef)},
        {"name": "recommend", "description": "The signed-in user's batch-scored recommendations.",
         "input_schema": {"type": "object", "additionalProperties": False,
                          "properties": {"top_n": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5}}}},
    ]


def run_tool(name: str, args: dict, gold_dir: Path, user_id: str | None, retriever=None) -> dict:
    if name == "list_metrics":
        return tools.list_metrics()
    if name == "query_metric":
        return tools.query_metric(gold_dir, args)
    if name == "find_products":
        return tools.find_products(gold_dir, args)
    if name == "search_reviews":
        return tools.search_reviews(retriever, args)
    if name == "anomaly_status":
        return tools.anomaly_status(gold_dir, args)
    if name == "recommend":
        if user_id is None:
            return {"ok": False, "error": {"kind": "no_user", "message": "Recommendations need a signed-in user."}}
        return tools.recommend(gold_dir, {**args, "user_id": user_id})
    return {"ok": False, "error": {"kind": "unknown_tool", "message": f"No tool named {name!r}."}}


def for_llm(result: dict) -> dict:
    """What the model sees: the result without SQL and bound parameters."""
    if "receipt" not in result:
        return result
    return {**result, "receipt": {k: v for k, v in result["receipt"].items() if k not in _HIDDEN}}


def as_json(result: dict) -> str:
    return json.dumps(for_llm(result), default=str)
