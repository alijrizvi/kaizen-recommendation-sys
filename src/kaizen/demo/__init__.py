"""A demo of the whole web app with made-up products and a stand-in for the AI (Phase 6.7).

    write_demo_gold(folder)                 # a tiny Gold lake, shaped to show every label
    create_demo_site(folder, web_dir)       # the real site, API, rules and auditor on top of it
    export_demo(out_dir)                    # its answers as JSON files, for the public static demo (ADR-016)

No data, API key or cost. The browser tests run on it, and so can anyone who clones the repo.
Every product is named "(demo)" and every answer starts with "[Demo answer]".
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

import duckdb
from fastapi import FastAPI

from kaizen.agent import ScriptedLLM, ask
from kaizen.agent._llm import LLMReply, ToolCall
from kaizen.api import create_app, create_site

__all__ = ["create_demo_site", "export_demo", "write_demo_gold"]

AS_OF = "2023-01-01"
# id, name, brand, category, price, flagged, [(days before AS_OF, stars, how many reviews)]
_PRODUCTS = [
    ("D1", "Quiet Headphones (demo)", "Acme", "Headphones & Audio", 199.99, False,
     [(d, 5, 9) for d in range(20, 400, 30)] + [(d, 4, 1) for d in range(20, 400, 30)]),                 # Strong Buy
    ("D2", "Fast Laptop (demo)", "Bolt", "Laptops & Accessories", 999.00, False,
     [(d, s, n) for d in range(20, 400, 30) for s, n in ((5, 6), (4, 3), (3, 3))]),                      # Buy
    ("D3", "Paper Tablet (demo)", "Folio", "Tablets & E-readers", 329.00, False,
     [(d, 5, 10) for d in range(110, 400, 30)] + [(d, 3, 10) for d in (20, 50, 80)]),                     # Wait: slipping
    ("D4", "Smart Lamp (demo)", None, "Smart Home & Wearables", None, False, [(d, 5, 12) for d in (15, 40, 65)]),  # new
    ("D5", "Crackly Earbuds (demo)", "Acme", "Headphones & Audio", 24.99, False,
     [(d, 2, 15) for d in range(20, 400, 30)]),                                                          # Skip: low
    ("D6", "Too-Good Laptop (demo)", "NoName", "Laptops & Accessories", 19.00, True, [(30, 5, 60)]),     # flagged
]
_CATEGORY_WORDS = {"laptop": "Laptops & Accessories", "headphone": "Headphones & Audio",
                   "tablet": "Tablets & E-readers"}
_RANKED = ["D1", "D5", "D2", "D3", "D4"]


def write_demo_gold(folder: Path) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("CREATE TABLE dim_product (product_id TEXT, product_name TEXT, brand TEXT, category TEXT, price DOUBLE, "
                "price_status TEXT, price_tier TEXT, average_rating DOUBLE, rating_number INT, is_flagged BOOLEAN)")
    con.execute("CREATE TABLE fact_review (review_id TEXT, product_id TEXT, user_id TEXT, date_id INT, review_ts TIMESTAMP, "
                "rating DOUBLE, verified BOOLEAN, helpful_vote INT, is_clean BOOLEAN, is_synthetic BOOLEAN)")
    con.execute("CREATE TABLE fact_anomaly_flag (product_id TEXT, reason TEXT, score DOUBLE, flagged_on DATE)")
    con.execute("CREATE TABLE fact_recommendation (user_id TEXT, product_id TEXT, rank INT, best_match_pct DOUBLE, "
                "model_version TEXT, as_of DATE)")
    for pid, name, brand, category, price, flagged, groups in _PRODUCTS:
        con.execute("INSERT INTO dim_product VALUES (?, ?, ?, ?, ?, 'ok', 'mid', 4.5, 100, ?)",
                    [pid, name, brand, category, price, flagged])
        for days, stars, n in groups:
            con.execute("""INSERT INTO fact_review
                SELECT $pid || '-' || $days || '-' || $stars || '-' || i, $pid, 'demo-' || i, 0,
                       CAST($as_of AS TIMESTAMP) - to_days(CAST($days AS INTEGER)), $stars, i % 10 <> 0, 0, true, false
                FROM range($n) AS t(i)""", {"pid": pid, "days": days, "stars": stars, "n": n, "as_of": AS_OF})
    con.execute("INSERT INTO fact_anomaly_flag VALUES ('D6', 'suspicious_low_price', 0.02, NULL)")
    shoppers = sorted(hashlib.sha256(f"demo-shopper-{i}".encode()).hexdigest() for i in range(3))
    for turn, shopper in enumerate(shoppers):                     # each shopper sees a different order
        for rank, pid in enumerate(_RANKED[turn:] + _RANKED[:turn], start=1):
            con.execute("INSERT INTO fact_recommendation VALUES (?, ?, ?, ?, 'demo', ?)",
                        [shopper, pid, rank, round(4.2 - 0.6 * rank, 1), AS_OF])
    for table in ("dim_product", "fact_review", "fact_anomaly_flag", "fact_recommendation"):
        con.execute(f"COPY {table} TO '{folder / table}.parquet' (FORMAT parquet)")
    con.close()
    return folder


def _demo_ask(question: str, gold_dir: Path, **kwargs):
    """The real agent loop, tools and auditor; only the two language models are scripted."""
    kwargs.pop("api_key", None)                                   # a visitor's key is never used in the demo
    usage = {"input_tokens": 4000, "output_tokens": 150}          # typical size, so the allowance moves
    q = question.lower()
    if "should i buy" in q:
        call = ToolCall("1", "recommend", {"top_n": 3})
    else:
        category = next((c for word, c in _CATEGORY_WORDS.items() if word in q), None)
        metric = "momentum" if "popular" in q else "bayesian_rating"
        call = ToolCall("1", "query_metric", {"metric": metric, "top_n": 3, "as_of": AS_OF,
                                                 "filters": {"category": category} if category else {}})

    def write(evidence: list[dict]) -> LLMReply:
        found = [r["product_name"] + (f": {r['display']}" if r.get("display") else "") for r in evidence[0].get("rows", [])]
        return LLMReply(f"[Demo answer] Top matches as of {AS_OF}: {', '.join(found) or 'none'}.", [], usage)

    return ask(question, gold_dir, router=ScriptedLLM([LLMReply(None, [call], usage), LLMReply("done", [], usage)]),
               composer=ScriptedLLM([write]), **kwargs)


def create_demo_site(folder: Path, web_dir: Path) -> FastAPI:
    os.environ["OPENAI_API_KEY"] = "demo-no-real-key"             # switches the free questions on; never sent anywhere
    return create_site(write_demo_gold(folder), web_dir, ask_fn=_demo_ask, budget_path=Path(folder) / "budget.sqlite")


# The example buttons on the Ask page (web/src/Ask.tsx); a browser test clicks every one.
EXAMPLE_QUESTIONS = ("What should I buy?", "Which laptops have the best ratings?",
                     "Which headphones are getting more popular?")


def export_demo(out_dir: Path | str) -> None:
    """Save the demo API's real responses as files, so the web app runs with no server.

    Pages are saved under their API path plus ".json"; answers go to ask.json as {shopper: {question: answer}}.
    """
    from fastapi.testclient import TestClient

    out_dir = Path(out_dir)

    def save(path: str, body: dict) -> None:
        file = out_dir / f"{path}.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(body, indent=1))

    def fetch(client: TestClient, path: str) -> dict:
        response = client.get(f"/{path}")
        response.raise_for_status()
        save(path, response.json())
        return response.json()

    with tempfile.TemporaryDirectory() as folder:
        gold = write_demo_gold(Path(folder))
        os.environ["OPENAI_API_KEY"] = "demo-no-real-key"
        app = create_app(gold, ask_fn=_demo_ask, budget_path=gold / "budget.sqlite")
        client = TestClient(app)
        shoppers = [u["id"] for u in fetch(client, "demo-users")["users"]]
        for shopper in shoppers:
            fetch(client, f"recommendations/{shopper}")
        for product in _PRODUCTS:
            fetch(client, f"products/{product[0]}")
        answers: dict[str, dict] = {}
        for shopper in shoppers:
            for question in EXAMPLE_QUESTIONS:
                response = TestClient(app).post("/ask", json={"question": question, "user": shopper})
                response.raise_for_status()
                answers.setdefault(shopper, {})[question] = response.json()
        save("ask", answers)
