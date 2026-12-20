"""Bronze ingest: stream source JSONL, keep raw lines plus audit columns, append idempotently."""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Iterator
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

from kaizen.pipeline._config import UNKNOWN, LakePaths, PipelineConfig, map_category

_CHUNK = 100_000


def load_state(paths: LakePaths) -> dict:
    return json.loads(paths.state_file.read_text()) if paths.state_file.exists() else {}


def save_state(paths: LakePaths, state: dict) -> None:
    paths.state_file.parent.mkdir(parents=True, exist_ok=True)
    paths.state_file.write_text(json.dumps(state, indent=2))


def _open(path: Path):
    if path.exists():
        return open(path, encoding="utf-8")
    gz = path.with_name(path.name + ".gz")
    if gz.exists():
        return gzip.open(gz, "rt", encoding="utf-8")
    raise FileNotFoundError(f"Missing source file: {path} (or {gz.name})")


def _lines(path: Path) -> Iterator[tuple[int, str, dict]]:
    with _open(path) as fh:
        for line_no, line in enumerate(fh):
            line = line.strip()
            if line:
                yield line_no, line, json.loads(line)


def _hash(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def _existing_hashes(folder: Path) -> set[str]:
    if not any(folder.glob("*.parquet")):
        return set()
    rows = duckdb.sql(f"SELECT content_hash FROM read_parquet('{folder}/*.parquet')").fetchall()
    return {r[0] for r in rows}


def _write(rows: list[dict], folder: Path, run_id: str, part: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)  # noqa: F841  (referenced by DuckDB below)
    duckdb.sql(f"COPY (SELECT * FROM df) TO '{folder}/run_{run_id}_{part:04d}.parquet' (FORMAT parquet)")


def _select_catalog(source_dir: Path, config: PipelineConfig) -> dict[str, tuple[int, str, str]]:
    """Top-N products per Kaizen category by rating count -> {asin: (line_no, raw_line, category)}."""
    best: dict[str, list[tuple[int, str, int, str]]] = {c: [] for c in config.taxonomy}
    for line_no, line, rec in _lines(source_dir / config.meta_file):
        category = map_category(rec.get("categories"), config.taxonomy)
        if category == UNKNOWN or not rec.get("parent_asin"):
            continue
        best[category].append((int(rec.get("rating_number") or 0), rec["parent_asin"], line_no, line))
    catalog = {}
    for category, items in best.items():
        for _, asin, line_no, line in sorted(items, key=lambda t: (-t[0], t[1]))[: config.per_category_limit]:
            catalog[asin] = (line_no, line, category)
    return catalog


def ingest_bronze(
    source_dir: Path,
    paths: LakePaths,
    config: PipelineConfig,
    replay_until: date,
    state: dict,
    run_id: str,
) -> tuple[int, int]:
    ingested_at = datetime.now(timezone.utc).isoformat()
    catalog = _select_catalog(source_dir, config)

    # Products (the candidate catalog) — append only lines not seen before.
    prod_dir = paths.bronze / "products"
    seen = _existing_hashes(prod_dir)
    products = []
    for asin, (line_no, line, _cat) in catalog.items():
        h = _hash(line)
        if h not in seen:
            seen.add(h)
            products.append({"raw_json": line, "content_hash": h, "source_file": config.meta_file,
                             "line_no": line_no, "run_id": run_id, "ingested_at": ingested_at,
                             "parent_asin": asin})
    if products:
        _write(products, prod_dir, run_id, 0)

    # Reviews — replay window (watermark, replay_until], catalog products only.
    rev_dir = paths.bronze / "reviews"
    seen = _existing_hashes(rev_dir)
    watermark = date.fromisoformat(state["watermark"]) if state.get("watermark") else None
    batch, part, total = [], 0, 0
    for line_no, line, rec in _lines(source_dir / config.reviews_file):
        asin = rec.get("parent_asin")
        if asin not in catalog or rec.get("timestamp") is None:
            continue
        day = datetime.fromtimestamp(int(rec["timestamp"]) / 1000, tz=timezone.utc).date()
        if day < config.history_start or day > replay_until or (watermark and day <= watermark):
            continue
        h = _hash(line)
        if h in seen:
            continue
        seen.add(h)
        batch.append({"raw_json": line, "content_hash": h, "source_file": config.reviews_file,
                      "line_no": line_no, "run_id": run_id, "ingested_at": ingested_at,
                      "parent_asin": asin})
        if len(batch) >= _CHUNK:
            _write(batch, rev_dir, run_id, part)
            total, part, batch = total + len(batch), part + 1, []
    if batch:
        _write(batch, rev_dir, run_id, part)
        total += len(batch)
    return len(products), total
