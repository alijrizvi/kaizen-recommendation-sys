"""Reliability guards: drift check (INV-13), surge noise floor (INV-09), calibration ratio (INV-10)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from kaizen.quality import drift_report, psi
from kaizen.recsys._reranker import calibration_report
from kaizen.spec import invariant_params

AS_OF = date(2023, 1, 1)


def _gold(path: Path, latest: dict, n_base_per_week: int = 200, n_latest_per_week: int = 200, seed: int = 0) -> Path:
    """Baseline year of ordinary reviews, then 4 latest weeks shaped by ``latest`` overrides."""
    rng = np.random.default_rng(seed)
    rows = []
    start = datetime.combine(AS_OF, datetime.min.time()) - timedelta(days=364 + 28)
    for week in range(56):
        latest_week = week >= 52
        n = n_latest_per_week if latest_week else n_base_per_week
        rating_p = latest.get("rating_p", [0.08, 0.05, 0.09, 0.2, 0.58]) if latest_week else [0.08, 0.05, 0.09, 0.2, 0.58]
        verified = latest.get("verified", 0.85) if latest_week else 0.85
        for _ in range(n):
            rows.append({
                "review_id": f"r{len(rows)}", "product_id": f"P{rng.integers(40)}", "user_id": f"U{rng.integers(5000)}",
                "review_ts": start + timedelta(days=week * 7 + float(rng.uniform(0, 7))),
                "rating": float(rng.choice([1, 2, 3, 4, 5], p=rating_p)), "verified": bool(rng.random() < verified),
                "helpful_vote": int(rng.poisson(1)), "is_clean": True, "is_synthetic": False,
            })
    products = pd.DataFrame({"product_id": [f"P{i}" for i in range(40)],
                             "category": ["A", "B", "C", "D"] * 10, "price": np.linspace(20, 900, 40)})
    path.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.register("r", pd.DataFrame(rows))
    con.execute(f"COPY r TO '{path}/fact_review.parquet' (FORMAT parquet)")
    con.register("p", products)
    con.execute(f"COPY p TO '{path}/dim_product.parquet' (FORMAT parquet)")
    return path


def test_psi_is_zero_for_identical_and_large_for_shifted():
    rng = np.random.default_rng(1)
    a = rng.normal(0, 1, 5000)
    assert psi(a, a) == pytest.approx(0.0, abs=1e-9)
    assert psi(a, rng.normal(0, 1, 5000)) < 0.05
    assert psi(a, rng.normal(1.5, 1, 5000)) > invariant_params("INV-13")["psi_alert"]


def test_stable_data_raises_no_alert(tmp_path):
    report = drift_report(_gold(tmp_path / "g", {}), AS_OF)
    assert report["status"] == "ok", report
    assert all(f["status"] == "ok" for f in report["features"].values())


def test_rating_inflation_is_flagged(tmp_path):
    report = drift_report(_gold(tmp_path / "g", {"rating_p": [0.01, 0.01, 0.02, 0.06, 0.90]}), AS_OF)
    assert report["features"]["rating"]["status"] in {"watch", "alert"}
    assert report["status"] in {"watch", "alert"}


def test_verified_share_collapse_is_alerted(tmp_path):
    report = drift_report(_gold(tmp_path / "g", {"verified": 0.2}), AS_OF)
    assert report["features"]["verified"]["status"] == "alert"
    assert report["status"] == "alert"


def test_coverage_fade_is_caught_by_the_volume_check(tmp_path):
    """The 2023 lesson: a collapsing review count is a data problem, not a demand signal."""
    report = drift_report(_gold(tmp_path / "g", {}, n_latest_per_week=40), AS_OF)
    assert report["volume"]["status"] == "alert"
    assert report["volume"]["ratio"] == pytest.approx(0.2, abs=0.05)
    assert report["status"] == "alert"


def test_too_little_data_is_not_an_alarm(tmp_path):
    report = drift_report(_gold(tmp_path / "g", {}, n_base_per_week=8, n_latest_per_week=8), AS_OF)
    assert report["status"] == "insufficient_data"


def test_calibration_needs_both_ece_and_ratio():
    """INV-10: tiny ECE alone is not enough when the model over-predicts 2x."""
    rng = np.random.default_rng(0)
    y = rng.random(200_000) < 0.004
    over = calibration_report(np.full(200_000, 0.008), y)
    assert over["ece"] <= invariant_params("INV-10")["max_expected_calibration_error"]
    assert not over["show_percentage"]
    fair = calibration_report(np.full(200_000, 0.0041), y)
    assert fair["show_percentage"]


def test_category_audit_reports_paths_and_finds_no_leaks(built_lake):
    from kaizen.pipeline import LakePaths
    from kaizen.quality import category_audit

    paths = LakePaths(built_lake)
    report = category_audit(paths.bronze, paths.silver)
    assert report["status"] == "ok" and report["excluded_found"] == 0
    assert len(report["categories"]) == 4
    assert all(c["products"] > 0 and c["top_paths"] for c in report["categories"].values())


def test_category_audit_flags_a_leak(tmp_path, source_dir):
    """Plant a Kindle novel that slips past the guard (as if the guard were weaker)."""
    import json as _json

    from kaizen.pipeline import LakePaths, PipelineConfig, run_pipeline
    from kaizen.quality import category_audit

    meta = source_dir / "meta_Electronics.jsonl"
    novel = {"main_category": "Books", "title": "A Novel (Kindle Edition)", "average_rating": 4.5, "rating_number": 99999,
             "features": [], "description": [], "price": "9.99", "images": [], "videos": [], "store": "Publisher",
             "categories": ["Electronics", "eBook Readers & Accessories"], "details": {}, "parent_asin": "NOVEL1",
             "bought_together": None}
    meta.write_text(meta.read_text() + _json.dumps(novel) + "\n")
    import kaizen.pipeline._ingest as ingest

    real = ingest.listing_category
    ingest.listing_category = lambda rec, tax: real({**rec, "main_category": "All Electronics"}, tax)  # weaker guard
    try:
        run_pipeline(source_dir, tmp_path / "lake", date(2022, 6, 30), PipelineConfig(per_category_limit=3))
    finally:
        ingest.listing_category = real
    paths = LakePaths(tmp_path / "lake")
    report = category_audit(paths.bronze, paths.silver)
    assert report["status"] == "alert" and report["excluded_found"] >= 1
