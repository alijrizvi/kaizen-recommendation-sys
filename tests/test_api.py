"""Phase 6.1: the FastAPI backend (ADR-015). Thin, read-only, typed, no raw ids in the browser."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from kaizen.api import create_app

ROOT = Path(__file__).resolve().parents[1]


def _uid(n: int) -> str:
    return hashlib.sha256(f"user-{n}".encode()).hexdigest()


@pytest.fixture
def gold(tmp_path: Path) -> Path:
    gold = tmp_path / "gold"
    gold.mkdir()
    con = duckdb.connect()
    con.execute("""CREATE TABLE p AS SELECT * FROM (VALUES
        ('P1', 'Quiet Headphones', 'Acme', 'Headphones', 199.99, false),
        ('P2', 'Fast Laptop', 'Bolt', 'Laptops', 999.00, false),
        ('P3', 'Scam Earbuds', 'Shady', 'Headphones', 9.99, true))
        AS t(product_id, product_name, brand, category, price, is_flagged)""")
    rows = []
    for n in range(1, 8):                                   # 7 shoppers, 3 picks each
        for rank, pid in enumerate(["P1", "P3", "P2"], start=1):
            rows.append(f"('{_uid(n)}', {rank}, '{pid}', 72.5, 'rf-v1', DATE '2023-01-01')")
    con.execute("CREATE TABLE r AS SELECT * FROM (VALUES " + ",".join(rows) +
                ") AS t(user_id, rank, product_id, best_match_pct, model_version, as_of)")
    con.execute("""CREATE TABLE v AS                       -- P1: 40 older + 10 recent five-star reviews; P2: none
        SELECT 'P1' AS product_id, 5.0 AS rating, true AS is_clean, false AS is_synthetic, true AS verified,
               TIMESTAMP '2022-12-20' - INTERVAL (CASE WHEN i < 10 THEN 0 ELSE 200 END) DAY AS review_ts
        FROM range(50) AS t(i)""")
    con.execute("CREATE TABLE f AS SELECT 'P3' AS product_id, 'suspicious_low_price' AS reason, 0.1 AS score, "
                "CAST(NULL AS DATE) AS flagged_on")
    con.execute(f"COPY f TO '{gold / 'fact_anomaly_flag.parquet'}' (FORMAT parquet)")
    con.execute(f"COPY v TO '{gold / 'fact_review.parquet'}' (FORMAT parquet)")
    con.execute(f"COPY p TO '{gold / 'dim_product.parquet'}' (FORMAT parquet)")
    con.execute(f"COPY r TO '{gold / 'fact_recommendation.parquet'}' (FORMAT parquet)")
    return gold


@pytest.fixture
def client(gold) -> TestClient:
    return TestClient(create_app(gold))


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_demo_users_are_aliases_never_hashed_ids(client):
    users = client.get("/demo-users").json()["users"]
    assert [u["id"] for u in users] == [f"shopper-{i}" for i in range(1, 6)]   # at most 5, stable order
    assert all(u["label"].startswith("Shopper ") for u in users)
    assert "user-" not in json.dumps(users) and not any(len(u["id"]) == 64 for u in users)


def test_recommendations_for_a_demo_user(client):
    body = client.get("/recommendations/shopper-1").json()
    picks = body["picks"]
    assert [p["product_id"] for p in picks] == ["P1", "P2"]                  # flagged P3 never served (INV-03)
    assert picks[0]["product_name"] == "Quiet Headphones" and picks[0]["best_match_pct"] == 72.5
    assert body["as_of"] == "2023-01-01" and body["model_version"] == "rf-v1"   # every pick dated (INV-04)
    assert "user_id" not in json.dumps(body) and _uid(1) not in json.dumps(body)


def test_every_pick_carries_advice_and_a_reason(client):
    picks = client.get("/recommendations/shopper-1").json()["picks"]
    assert [(p["decision"], p["decision_reason"]) for p in picks] == [
        ("Strong Buy", "Highly rated, lately too"), ("Wait", "Too few reviews to judge")]     # INV-17


def test_skips_go_last_and_ranks_follow_the_shown_order(client, gold):
    path = gold / "fact_review.parquet"
    low = duckdb.sql(f"SELECT * REPLACE (2.0 AS rating) FROM read_parquet('{path}')").df()     # P1 is now poorly rated
    duckdb.from_df(low).write_parquet(str(path))
    picks = client.get("/recommendations/shopper-1").json()["picks"]
    assert [(p["rank"], p["product_id"], p["decision"]) for p in picks] == [(1, "P2", "Wait"), (2, "P1", "Skip")]


def test_unknown_demo_user_is_404_and_raw_ids_are_refused(client):
    assert client.get("/recommendations/shopper-99").status_code == 404
    assert client.get(f"/recommendations/{_uid(1)}").status_code == 404      # only aliases are accepted


def test_not_scored_yet_is_503(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    c = TestClient(create_app(empty))
    assert c.get("/demo-users").status_code == 503
    assert c.get("/recommendations/shopper-1").status_code == 503


def test_api_is_read_only(client):
    paths = client.get("/openapi.json").json()["paths"]
    writes = {(path, m) for path, ops in paths.items() for m in ops if m != "get"}
    assert writes == {("/ask", "post")}      # owner-approved 2026-12-31: a question, never a data write (INV-07)


def test_openapi_schema_types_every_response(client):
    schema = client.get("/openapi.json").json()
    names = set(schema["components"]["schemas"])
    assert {"Pick", "Recommendations", "DemoUsers", "DemoUser", "Health"} <= names
    pick = schema["components"]["schemas"]["Pick"]["properties"]
    assert {"rank", "product_id", "product_name", "brand", "category", "price", "best_match_pct"} <= set(pick)


# --- 6.2: the contract file the TypeScript types are generated from ---

def test_committed_openapi_contract_is_fresh():
    from kaizen.api import openapi_schema

    committed = json.loads((ROOT / "contracts/openapi.json").read_text())
    assert committed == openapi_schema(), (
        "contracts/openapi.json is stale: run `uv run python scripts/export_openapi.py`")


def test_contract_needs_no_data_to_build(tmp_path):
    from kaizen.api import openapi_schema

    assert openapi_schema()["info"]["title"] == "Kaizen API"                 # CI has no lake


# --- 6.4: the product page ---

def test_product_page_shows_governed_numbers_and_advice(client):
    body = client.get("/products/P1").json()
    assert body["product_name"] == "Quiet Headphones" and body["price"] == 199.99
    assert body["as_of"] == "2023-01-01"                                      # the price is dated (INV-04)
    assert (body["decision"], body["decision_reason"]) == ("Strong Buy", "Highly rated, lately too")
    assert body["avg_rating"] == 5.0 and body["review_count"] == 50
    assert body["verified_share"] == 1.0 and body["warnings"] == []


def test_product_page_counts_reviews_for_the_last_12_months_with_gaps_as_zero(client):
    months = client.get("/products/P1").json()["monthly_reviews"]
    assert len(months) == 12 and months[0]["month"] == "2022-01" and months[-1]["month"] == "2022-12"
    counts = {m["month"]: m["reviews"] for m in months}
    assert counts["2022-12"] == 10 and counts["2022-06"] == 40 - counts["2022-05"] and counts["2022-08"] == 0


def test_flagged_product_page_says_skip_and_why(client):
    body = client.get("/products/P3").json()
    assert body["decision"] == "Skip" and body["avg_rating"] is None          # flagged: no metrics shown
    assert any("scam" in w for w in body["warnings"])


def test_product_without_enough_reviews_has_no_rating(client):
    body = client.get("/products/P2").json()
    assert body["avg_rating"] is None and body["review_count"] is None and body["decision"] == "Wait"


def test_unknown_product_is_404_and_unscored_lake_is_503(client, tmp_path):
    assert client.get("/products/NOPE").status_code == 404
    assert client.get("/products/bad%20id!").status_code == 404
    assert TestClient(create_app(tmp_path)).get("/products/P1").status_code == 503


# --- 6.7: the production site ---

def test_site_serves_the_web_app_and_the_api_together(gold, tmp_path):
    from kaizen.api import create_site

    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("<h1>Kaizen</h1>")
    site = TestClient(create_site(gold, web, budget_path=tmp_path / "b.sqlite"))
    page = site.get("/")
    assert page.status_code == 200 and "Kaizen" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]   # no outside scripts can run
    assert site.get("/api/health").json() == {"status": "ok"}
    assert "/ask" in site.get("/api/ask/allowance").request.url.path
    assert site.get("/../pyproject.toml").status_code == 404                  # only the built files
