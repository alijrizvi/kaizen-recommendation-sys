"""Compile a governed metric into bound, bounded, read-only SQL and run it on Gold."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from kaizen._duck import gold_connection
from kaizen.semantic._model import Metric, SemanticModel


class InvalidRequestError(ValueError):
    """The request names something the semantic layer does not offer. The agent should ask, not guess."""


class ComingSoonError(LookupError):
    """The metric is defined but its data does not exist yet (e.g. price history DLC)."""


@dataclass
class MetricResult:
    rows: list[dict]
    receipt: dict


_PLACEHOLDER = "/*FILTER*/"
_DISPLAY = {
    "log_ratio": lambda v: f"{math.expm1(v) * 100:+.0f}%",
    "reviews_per_week": lambda v: f"{v:.1f} per week",
    "stars": lambda v: f"{v:.2f} stars",
    "stars_change": lambda v: f"{v:+.2f} stars",
    "share": lambda v: f"{v * 100:.0f}%",
    "percentile": lambda v: f"{v:.0f} / 100",
    "reviews": lambda v: f"{v:.0f} reviews",
}


def _validate(model: SemanticModel, name: str, filters: dict | None, top_n: int, order: str) -> Metric:
    if name not in model.metrics:
        raise InvalidRequestError(f"Unknown metric '{name}'. Available: {sorted(model.metrics)}")
    metric = model.metrics[name]
    if metric.status == "coming_soon":
        raise ComingSoonError(f"'{name}' is coming soon: {metric.raw.get('caveat', 'its data is not available yet.')}")
    if not isinstance(top_n, int) or isinstance(top_n, bool) or not 1 <= top_n <= model.max_rows:
        raise InvalidRequestError(f"top_n must be an integer from 1 to {model.max_rows}.")
    if order not in {"asc", "desc"}:
        raise InvalidRequestError("order must be 'asc' or 'desc'.")
    allowed = model.allowed_filters(metric)
    for key, value in (filters or {}).items():
        if key not in allowed:
            raise InvalidRequestError(f"Filter '{key}' is not allowed for '{name}'. Allowed: {allowed}")
        dim = model.dimensions[key]
        if dim.type == "enum" and value not in dim.values:
            raise InvalidRequestError(f"'{value}' is not a valid {key}. Choose one of: {list(dim.values)}")
        if dim.type == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise InvalidRequestError(f"Filter '{key}' must be a number.")
        if dim.type == "string" and (not isinstance(value, str) or not 0 < len(value) <= 200):
            raise InvalidRequestError(f"Filter '{key}' must be text of 1-200 characters.")
    return metric


def compile_metric(
    model: SemanticModel, name: str, filters: dict | None, as_of: date, top_n: int = 10, order: str = "desc"
) -> tuple[str, str, dict, Metric]:
    """Return (query SQL, suppressed-count SQL, bound params, metric). Values are never pasted into SQL."""
    metric = _validate(model, name, filters, top_n, order)
    template = metric.template_path.read_text()
    if template.count(_PLACEHOLDER) != 1:
        raise RuntimeError(f"Template for '{name}' must contain {_PLACEHOLDER} exactly once.")
    fragment, params = "", {}
    for key, value in sorted((filters or {}).items()):
        dim = model.dimensions[key]
        fragment += f" AND {dim.column} {dim.op} $f_{key}"
        params[f"f_{key}"] = value
    body = template.replace(_PLACEHOLDER, fragment)
    tiebreak = "product_id" if metric.grain == "product" else "category"
    query = (f"SELECT * FROM (\n{body}\n) AS m\nWHERE n >= $min_n\n"
             f"ORDER BY value {order.upper()} NULLS LAST, {tiebreak}\nLIMIT $top_n")
    suppressed = f"SELECT count(*) FROM (\n{body}\n) AS m WHERE n < $min_n"
    params |= {"as_of": datetime.combine(as_of, datetime.min.time()), "min_n": metric.min_n, "top_n": top_n}
    params |= {k: v for k, v in metric.params.items()}
    return query, suppressed, params, metric


def _bound(sql: str, params: dict) -> dict:
    used = set(re.findall(r"\$(\w+)", sql))
    return {k: v for k, v in params.items() if k in used}


def _clean(value):
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def run_metric_values(model: SemanticModel, gold_dir: Path, names: tuple[str, ...], product_ids: list[str],
                      as_of: date) -> dict[str, dict[str, dict]]:
    """{metric: {product_id: {"value", "n"}}} for chosen products; rows below min_n are left out."""
    con = gold_connection(gold_dir, ("dim_product", "fact_review"))
    out = {}
    for name in names:
        _, _, params, metric = compile_metric(model, name, None, as_of)
        if metric.grain != "product":
            raise InvalidRequestError(f"'{name}' is not a per-product metric.")
        body = metric.template_path.read_text().replace(_PLACEHOLDER, "")
        sql = (f"SELECT product_id, value, n FROM (\n{body}\n) AS m\n"
               "WHERE n >= $min_n AND product_id IN (SELECT unnest($product_ids))")
        rows = con.execute(sql, _bound(sql, params | {"product_ids": product_ids})).fetchall()
        out[name] = {pid: {"value": float(value), "n": int(n)} for pid, value, n in rows}
    con.close()
    return out


def run_metric(model: SemanticModel, gold_dir: Path, name: str, filters: dict | None, as_of: date,
               top_n: int = 10, order: str = "desc") -> MetricResult:
    query, suppressed_sql, params, metric = compile_metric(model, name, filters, as_of, top_n, order)
    con = gold_connection(gold_dir, ("dim_product", "fact_review"))
    cur = con.execute(query, _bound(query, params))
    cols = [c[0] for c in cur.description]
    rows = [{c: _clean(v) for c, v in zip(cols, rec)} for rec in cur.fetchall()]
    suppressed = con.execute(suppressed_sql, _bound(suppressed_sql, params)).fetchall()[0][0]
    con.close()
    fmt = _DISPLAY.get(metric.unit, lambda v: f"{v:.3g}")
    for row in rows:
        row["display"] = fmt(row["value"]) if row.get("value") is not None else None
    safe_params = {k: (v.date().isoformat() if isinstance(v, datetime) else v) for k, v in params.items()}
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()
    receipt = {
        "metric": name,
        "definition_version": model.version,
        "formula": metric.raw.get("formula"),
        "unit": metric.unit,
        "as_of": as_of.isoformat(),
        "filters": dict(filters or {}),
        "order": order,
        "top_n": top_n,
        "min_n": metric.min_n,
        "row_count": len(rows),
        "suppressed_below_min_n": int(suppressed),
        "caveat": metric.raw.get("caveat"),
        "sql": query,
        "params": safe_params,
        "digest": digest,
    }
    return MetricResult(rows=rows, receipt=receipt)
