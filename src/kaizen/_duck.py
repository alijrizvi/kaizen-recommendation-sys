"""One way to open Gold: an in-memory DuckDB connection with views over the Parquet files.

Views read the files; nothing is ever written back, so every tool and metric is read-only
by construction (the valet key: it can drive, it can't open the trunk).
"""

from __future__ import annotations

from pathlib import Path

import duckdb

GOLD_TABLES = ("dim_product", "fact_review", "fact_anomaly_flag", "fact_recommendation")


def gold_connection(gold_dir: Path, tables: tuple[str, ...] = GOLD_TABLES) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("CREATE SCHEMA gold")
    for table in tables:
        path = str(Path(gold_dir) / f"{table}.parquet").replace("'", "''")
        con.execute(f"CREATE VIEW gold.{table} AS SELECT * FROM read_parquet('{path}')")
    return con
