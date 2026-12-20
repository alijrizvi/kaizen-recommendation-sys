"""Run the Silver and Gold SQL files on DuckDB."""

from __future__ import annotations

import json
from importlib import resources

import duckdb

from kaizen.pipeline._config import LakePaths, PipelineConfig, map_category


def _connect(config: PipelineConfig) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()

    def kaizen_category(categories_json: str | None) -> str:
        return map_category(json.loads(categories_json) if categories_json else None, config.taxonomy)

    con.create_function("kaizen_category", kaizen_category, ["VARCHAR"], "VARCHAR")
    return con


def _run_sql(con: duckdb.DuckDBPyConnection, name: str, tokens: dict[str, str]) -> None:
    sql = resources.files("kaizen.pipeline").joinpath("sql", name).read_text()
    for key, value in tokens.items():
        sql = sql.replace(key, value)
    for statement in sql.split(";\n"):
        if statement.strip() and not all(
            line.strip().startswith("--") or not line.strip() for line in statement.splitlines()
        ):
            con.execute(statement)


def _count(con: duckdb.DuckDBPyConnection, path: str, where: str = "") -> int:
    return con.execute(f"SELECT count(*) FROM read_parquet('{path}') {where}").fetchone()[0]


def build_silver(paths: LakePaths, config: PipelineConfig) -> dict[str, int]:
    paths.silver.mkdir(parents=True, exist_ok=True)
    tokens = {"__BRONZE__": str(paths.bronze), "__SILVER__": str(paths.silver)}
    con = _connect(config)
    _run_sql(con, "silver_products.sql", tokens)
    _run_sql(con, "silver_reviews.sql", tokens)
    return {
        "silver_products": _count(con, f"{paths.silver}/products.parquet"),
        "silver_reviews": _count(con, f"{paths.silver}/reviews.parquet"),
        "quarantined": _count(con, f"{paths.silver}/quarantine.parquet"),
    }


def build_gold(paths: LakePaths, config: PipelineConfig) -> dict[str, int]:
    paths.gold.mkdir(parents=True, exist_ok=True)
    tokens = {
        "__SILVER__": str(paths.silver),
        "__GOLD__": str(paths.gold),
        "__BURST_MIN__": str(int(config.burst_min_reviews)),
        "__BURST_SHARE__": str(float(config.burst_max_verified_share)),
        "__LOW_PRICE__": str(float(config.low_price_ratio)),
    }
    con = _connect(config)
    _run_sql(con, "gold.sql", tokens)
    return {
        "flagged_products": con.execute(
            f"SELECT count(DISTINCT product_id) FROM read_parquet('{paths.gold}/fact_anomaly_flag.parquet')"
        ).fetchone()[0],
        "gold_products": _count(con, f"{paths.gold}/dim_product.parquet"),
        "gold_reviews": _count(con, f"{paths.gold}/fact_review.parquet"),
    }
