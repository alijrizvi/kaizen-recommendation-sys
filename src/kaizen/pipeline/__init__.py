"""Kaizen data pipeline: replay ingest → Bronze → Silver → anomaly gate → Gold.

The anomaly gate = rules (in gold.sql) + an Isolation Forest (kaizen.anomaly), ADR-011.

Public interface (deep module): ``run_pipeline(source_dir, lake_dir, replay_until, config)``.
Everything else is private. Layer folders follow ADR-006:
``01_raw/amazon`` = Bronze · ``02_interim`` = Silver · ``03_processed`` = Gold.
"""

from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path

from kaizen.anomaly import score_products
from kaizen.spec import invariant_params
from kaizen.pipeline._config import LakePaths, PipelineConfig, RunReport
from kaizen.pipeline._ingest import ingest_bronze, load_state, save_state
from kaizen.pipeline._transform import build_gold, build_silver

__all__ = ["LakePaths", "PipelineConfig", "RunReport", "run_pipeline"]


def run_pipeline(
    source_dir: Path,
    lake_dir: Path,
    replay_until: date,
    config: PipelineConfig | None = None,
) -> RunReport:
    """Ingest the next replay window and rebuild Silver and Gold.

    Idempotent: re-running with the same ``replay_until`` adds no Bronze rows.
    """
    config = config or PipelineConfig()
    paths = LakePaths(Path(lake_dir))
    run_id = uuid.uuid4().hex[:12]
    state = load_state(paths)
    new_products, new_reviews = ingest_bronze(Path(source_dir), paths, config, replay_until, state, run_id)
    silver_counts = build_silver(paths, config)
    score_products(
        paths.silver,
        min_reviews=config.iforest_min_reviews,
        contamination=config.iforest_contamination or invariant_params("INV-12")["forest_flag_share"],
        seed=config.iforest_seed,
    )
    gold_counts = build_gold(paths, config)
    save_state(paths, {"watermark": replay_until.isoformat(), "last_run_id": run_id})
    return RunReport(
        run_id=run_id,
        bronze_new_products=new_products,
        bronze_new_reviews=new_reviews,
        **silver_counts,
        **gold_counts,
    )
