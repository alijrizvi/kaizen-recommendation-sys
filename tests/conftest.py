from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
from amazon_fixture import write_fixture  # noqa: E402

from kaizen.pipeline import PipelineConfig, run_pipeline  # noqa: E402


@pytest.fixture
def source_dir(tmp_path: Path) -> Path:
    return write_fixture(tmp_path / "source")


@pytest.fixture
def config() -> PipelineConfig:
    # Small catalog for the fixture: 3 products per category.
    return PipelineConfig(per_category_limit=3, history_start=date(2019, 1, 1), burst_min_reviews=20)


@pytest.fixture
def built_lake(tmp_path: Path, source_dir: Path, config: PipelineConfig) -> Path:
    lake = tmp_path / "lake"
    run_pipeline(source_dir, lake, replay_until=date(2022, 6, 30), config=config)
    return lake
