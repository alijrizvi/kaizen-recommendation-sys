"""Load and validate semantic/metrics.yml: the only source of metric definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
METRICS_PATH = REPO / "semantic" / "metrics.yml"
SQL_DIR = REPO / "semantic" / "sql"


@dataclass(frozen=True)
class Dimension:
    name: str
    column: str
    type: str                       # enum | string | number
    values: tuple = ()
    op: str = "="


@dataclass(frozen=True)
class Metric:
    name: str
    grain: str                      # product | category
    unit: str
    min_n: int
    status: str                     # active | coming_soon
    params: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)

    @property
    def template_path(self) -> Path:
        return SQL_DIR / f"{self.name}.sql"


@dataclass(frozen=True)
class SemanticModel:
    version: str
    default_as_of: str
    max_rows: int
    dimensions: dict
    metrics: dict

    def allowed_filters(self, metric: Metric) -> list[str]:
        """Product-grain metrics accept every dimension; category-grain only 'category'."""
        return list(self.dimensions) if metric.grain == "product" else ["category"]


@cache
def load_model(path: Path = METRICS_PATH) -> SemanticModel:
    spec = yaml.safe_load(path.read_text())["semantic_model"]
    dims = {
        d["name"]: Dimension(d["name"], d["column"], d["type"], tuple(d.get("values", ())), d.get("op", "="))
        for d in spec["dimensions"]
    }
    metrics = {
        m["name"]: Metric(m["name"], m["grain"], m["unit"], int(m["min_n"]), m["status"], dict(m.get("params") or {}), m)
        for m in spec["metrics"]
    }
    return SemanticModel(str(spec["version"]), str(spec["default_as_of"]), int(spec["max_rows"]), dims, metrics)
