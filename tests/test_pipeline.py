"""Slice 0 pipeline tests: each encodes a rule from docs/DATA_ENGINEERING_STANDARDS.md or SPEC."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import duckdb
import pytest

from kaizen.pipeline import LakePaths, run_pipeline


def q(sql: str):
    return duckdb.sql(sql).fetchall()


def test_bronze_ingest_is_idempotent(tmp_path, source_dir, config):
    lake = tmp_path / "lake"
    first = run_pipeline(source_dir, lake, replay_until=date(2022, 6, 30), config=config)
    again = run_pipeline(source_dir, lake, replay_until=date(2022, 6, 30), config=config)
    assert first.bronze_new_reviews > 0 and first.bronze_new_products > 0
    assert again.bronze_new_reviews == 0 and again.bronze_new_products == 0


def test_replay_is_incremental_and_never_loads_the_future(tmp_path, source_dir, config):
    lake = tmp_path / "lake"
    paths = LakePaths(lake)
    run_pipeline(source_dir, lake, replay_until=date(2021, 6, 30), config=config)
    max_ts = q(f"SELECT max(review_ts) FROM read_parquet('{paths.silver}/reviews.parquet')")[0][0]
    assert max_ts.date() <= date(2021, 6, 30)
    second = run_pipeline(source_dir, lake, replay_until=date(2022, 6, 30), config=config)
    assert second.bronze_new_reviews > 0


def test_silver_has_no_duplicate_reviews(built_lake):
    dupes = q(f"""
        SELECT review_id, count(*) FROM read_parquet('{LakePaths(built_lake).silver}/reviews.parquet')
        GROUP BY review_id HAVING count(*) > 1""")
    assert dupes == []


def test_retried_review_keeps_latest_version(built_lake):
    texts = q(f"""SELECT review_text FROM read_parquet('{LakePaths(built_lake).silver}/reviews.parquet')
                  WHERE review_text LIKE 'Edited:%'""")
    assert len(texts) == 1


def test_invalid_rows_go_to_quarantine_with_reasons(built_lake):
    reasons = {r[0] for r in q(f"SELECT dq_reason FROM read_parquet('{LakePaths(built_lake).silver}/quarantine.parquet')")}
    assert {"missing_rating", "rating_out_of_range"} <= reasons


def test_prices_parse_to_decimal_with_status(built_lake):
    rows = dict(q(f"""SELECT product_id, price FROM read_parquet('{LakePaths(built_lake).silver}/products.parquet')"""))
    status = dict(q(f"""SELECT product_id, price_status FROM read_parquet('{LakePaths(built_lake).silver}/products.parquet')"""))
    assert rows["TABLETS2"] == Decimal("1249.99")          # "$1,249.99"
    assert rows["LAPTOPS1"] == Decimal("1249.99")          # European "1.249,99"
    assert rows["AUDIO2"] is None and status["AUDIO2"] == "missing"
    assert rows["SMART1"] == Decimal("129.00") and status["SMART1"] == "range"


def test_product_names_are_trimmed(built_lake):
    names = [r[0] for r in q(f"SELECT product_name FROM read_parquet('{LakePaths(built_lake).silver}/products.parquet')")]
    assert all(n == n.strip() for n in names)


def test_unmapped_categories_never_reach_gold(built_lake):
    cats = {r[0] for r in q(f"SELECT DISTINCT category FROM read_parquet('{LakePaths(built_lake).gold}/dim_product.parquet')")}
    assert cats == {"Tablets & E-readers", "Laptops & Accessories", "Headphones & Audio", "Smart Home & Wearables"}


def test_users_are_hashed_in_gold(built_lake):
    ids = [r[0] for r in q(f"SELECT user_id FROM read_parquet('{LakePaths(built_lake).gold}/dim_user.parquet')")]
    assert ids and not any(i.startswith("USER") for i in ids)
    assert all(len(i) == 64 for i in ids)


def test_anomaly_gate_flags_burst_and_low_price(built_lake):
    gold = LakePaths(built_lake).gold
    flags = set(q(f"SELECT product_id, reason FROM read_parquet('{gold}/fact_anomaly_flag.parquet')"))
    assert ("AUDIO1", "review_burst") in flags
    assert ("SMART2", "suspicious_low_price") in flags
    clean = q(f"""SELECT count(*) FROM read_parquet('{gold}/fact_review.parquet')
                  WHERE product_id = 'AUDIO1' AND is_clean AND NOT verified""")[0][0]
    assert clean == 0


def test_fact_review_grain_is_one_row_per_review(built_lake):
    total, distinct = q(f"""SELECT count(*), count(DISTINCT review_id)
                            FROM read_parquet('{LakePaths(built_lake).gold}/fact_review.parquet')""")[0]
    assert total == distinct > 0


# --- Category guard (slice 4.2 fix: Kindle novels leaked into Tablets & E-readers) ---------
@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (["Kindle Store", "Kindle eBooks", "Literature & Fiction"], "UNKNOWN"),
        (["Books", "Literature & Fiction"], "UNKNOWN"),
        (["Electronics", "eBook Readers & Accessories", "Kindle E-readers"], "Tablets & E-readers"),
        (["Electronics", "Computers & Accessories", "Laptops", "Chromebooks"], "Laptops & Accessories"),
        (["Electronics", "Computers & Accessories", "Laptops", "Traditional Laptops"], "Laptops & Accessories"),
    ],
)
def test_category_guard_blocks_whole_levels_not_substrings(path, expected):
    from kaizen.pipeline._config import DEFAULT_TAXONOMY, map_category

    assert map_category(path, DEFAULT_TAXONOMY) == expected


def test_listing_guard_uses_amazons_main_category():
    from kaizen.pipeline._config import DEFAULT_TAXONOMY, listing_category

    reader_path = ["Electronics", "eBook Readers & Accessories"]
    assert listing_category({"main_category": "Books", "categories": reader_path}, DEFAULT_TAXONOMY) == "UNKNOWN"
    assert listing_category({"main_category": "All Electronics", "categories": reader_path}, DEFAULT_TAXONOMY) == "Tablets & E-readers"
