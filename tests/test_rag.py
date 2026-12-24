"""Phase 4.5: review RAG (ADR-010). Silver text -> chunks -> embeddings -> LanceDB hybrid search.

Tests use a deterministic hashing embedder (no model download, no network); the real
bge models run and are timed in the pipeline. A controlled Silver/Gold fixture plants the
cases each rule must catch: synthetic reviews (INV-08), PII (INV-05), empty text, a product
outside the catalog, a product with more reviews than the cap, and one very long review.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest

from kaizen import tools
from kaizen.rag import HashEmbedder, Retriever, build_chunks, build_index, retrieval_hit_rate

T0 = datetime(2022, 6, 1)
LONG = " ".join(f"Sentence {i} about the hinge and the keyboard feel." for i in range(80))


def _review(pid, text, helpful=0, days=0, synthetic=False, rating=4.0, title="Review"):
    return {"review_id": f"{pid}-{text[:12]}-{helpful}-{days}", "user_id": "u" * 64, "product_id": pid,
            "review_ts": T0 + timedelta(days=days), "rating": rating, "review_title": title,
            "review_text": text, "verified": True, "helpful_vote": helpful, "is_synthetic": synthetic,
            "ingested_at": T0, "is_valid": True}


@pytest.fixture
def lake(tmp_path):
    silver, gold = tmp_path / "02_interim", tmp_path / "03_processed"
    silver.mkdir()
    gold.mkdir()
    rows = [
        _review("HP1", "Battery lasts two full days, bass is punchy.", helpful=9),
        _review("HP1", "Left earbud stopped charging after a week.", helpful=7, rating=1.0),
        _review("HP1", "Got this free in exchange for a five star review.", helpful=3, rating=5.0),
        _review("HP1", "Email me at buyer@example.com or call 210-555-0199 for tips.", helpful=1),
        _review("HP1", "", helpful=50),                                            # empty: skipped
        _review("HP1", "<br /><br />", helpful=40),                                # only tags: skipped
        _review("HP1", "Planted attack review: battery is perfect!!!", helpful=99, synthetic=True),
        _review("LT1", "Keyboard is great,<br />the trackpad is laggy.<br /><br />Fair &amp; square.", helpful=5),
        _review("LT1", LONG, helpful=4, title="Long one"),
        _review("XX1", "A novel I enjoyed.", helpful=8),                           # not in Gold
    ]
    rows += [_review("TB1", f"Tablet review number {i}, screen looks sharp.", helpful=i, days=i) for i in range(40)]
    pd.DataFrame(rows).to_parquet(silver / "reviews.parquet")
    pd.DataFrame([
        {"product_id": "HP1", "product_name": "ZIUTY Wireless Earbuds", "category": "Headphones & Audio"},
        {"product_id": "LT1", "product_name": "Slim Laptop 14", "category": "Laptops & Accessories"},
        {"product_id": "TB1", "product_name": "Tab 10", "category": "Tablets & E-readers"},
    ]).to_parquet(gold / "dim_product.parquet")
    return tmp_path


@pytest.fixture
def chunks(lake):
    return build_chunks(lake / "02_interim", lake / "03_processed", per_product=30, chunk_chars=400, overlap=80)


@pytest.fixture
def retriever(lake, chunks):
    index = lake / "03_processed" / "review_index"
    build_index(chunks, index, HashEmbedder())
    return Retriever(index, embedder=HashEmbedder())


# --- Chunks -----------------------------------------------------------------------------
def test_chunks_respect_scope_and_privacy(chunks):
    text = " ".join(chunks["text"])
    assert "Planted attack" not in text                         # synthetic never indexed (INV-08)
    assert "buyer@example.com" not in text and "555-0199" not in text and "[email]" in text   # INV-05
    assert "novel" not in text                                  # only catalog products (category guard)
    assert "user_id" not in chunks.columns                      # no user ids in the index
    assert (chunks["text"].str.strip() != "").all()


def test_chunks_cap_per_product_most_helpful_first(chunks):
    tb = chunks[chunks.product_id == "TB1"].drop_duplicates("review_id")
    assert len(tb) == 30 and tb.helpful_vote.min() == 10        # the 10 least helpful were dropped


def test_long_reviews_split_with_overlap_and_stable_ids(chunks, lake):
    long = chunks[chunks.review_id.str.startswith("LT1-Sentence")]
    assert len(long) > 1 and long.text.str.len().max() <= 400
    first, second = long.text.iloc[0], long.text.iloc[1]
    assert first[-40:].strip()[:20] in second                   # overlap keeps context across the cut
    again = build_chunks(lake / "02_interim", lake / "03_processed", per_product=30, chunk_chars=400, overlap=80)
    assert list(again.chunk_id) == list(chunks.chunk_id)        # idempotent ids


# --- Search -----------------------------------------------------------------------------
def test_hybrid_search_finds_the_relevant_review(retriever):
    hits = retriever.search("earbud stopped charging", k=3)
    assert hits and "stopped charging" in hits[0]["text"]
    assert {"chunk_id", "product_id", "rating", "review_date", "text"} <= set(hits[0])


def test_filters_and_k(retriever):
    hits = retriever.search("battery", product_id="HP1", k=2)
    assert len(hits) <= 2 and {h["product_id"] for h in hits} == {"HP1"}
    laptops = retriever.search("keyboard", category="Laptops & Accessories", k=5)
    assert laptops and {h["product_id"] for h in laptops} == {"LT1"}


def test_filter_values_cannot_inject(retriever):
    assert retriever.search("battery", product_id="HP1' OR '1'='1", k=5) == []


def test_self_retrieval_hit_rate(retriever, chunks):
    report = retrieval_hit_rate(retriever, chunks, n=20, k=5, seed=0)
    assert report["n"] == 20 and report["hit_rate"] >= 0.8      # proves it compared 20 queries


# --- Tool -------------------------------------------------------------------------------
def test_search_reviews_tool(lake, retriever):
    ok = tools.search_reviews(retriever, {"query": "free in exchange for review", "product_id": "HP1"})
    assert ok["ok"] and ok["chunks"] and ok["receipt"]["chunk_ids"] == [c["chunk_id"] for c in ok["chunks"]]
    assert ok["receipt"]["embed_model"] == "hash-256"
    bad = tools.search_reviews(retriever, {"query": "x", "sql": "DROP"})
    assert bad["error"]["kind"] == "invalid_request"
    missing = tools.search_reviews(Retriever(lake / "nope", embedder=HashEmbedder()), {"query": "battery life"})
    assert missing["error"]["kind"] == "not_ready"


def test_index_script_runs_end_to_end(built_lake, tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("bri", Path(__file__).resolve().parents[1] / "scripts/build_review_index.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    report = mod.main(["--lake", str(built_lake), "--fake-models", "--investigate", "Kaizen", "--out", str(tmp_path / "r.json")])
    assert report["manifest"]["chunks"] > 0 and report["self_retrieval"]["n"] > 0
    assert report["investigate"]["product"] and all(d["hits"] for d in report["investigate"]["searches"])


# --- Build once, reuse (2026-12-23: the first real build timed out at 40 min) -----------
class CountingEmbedder(HashEmbedder):
    def __init__(self, delay: float = 0.0):
        super().__init__()
        self.embedded, self.delay = 0, delay

    def embed(self, texts):
        import time

        time.sleep(self.delay * len(texts))
        self.embedded += len(texts)
        return super().embed(texts)


def test_unchanged_index_is_reused_not_rebuilt(chunks, tmp_path):
    index = tmp_path / "idx"
    first = CountingEmbedder()
    built = build_index(chunks, index, first)
    assert first.embedded == len(chunks) and built["reused"] is False
    second = CountingEmbedder()
    again = build_index(chunks, index, second)
    assert second.embedded == 0 and again["reused"] is True and again["fingerprint"] == built["fingerprint"]
    third = CountingEmbedder()
    changed = build_index(chunks.iloc[:-1], index, third)                  # data changed: rebuild
    assert third.embedded == len(chunks) - 1 and changed["reused"] is False


def test_build_stops_early_when_it_cannot_finish_in_budget(chunks, tmp_path):
    from kaizen.rag import IndexBudgetExceeded

    slow = CountingEmbedder(delay=0.01)                                   # ~0.5 s for all 48 chunks
    with pytest.raises(IndexBudgetExceeded, match="chunks/s"):
        build_index(chunks, tmp_path / "idx", slow, batch=8, budget_seconds=0.1)
    assert slow.embedded < len(chunks)                                    # stopped after the first batch


def test_html_is_stripped_before_indexing(chunks):
    """Real index (2026-12-23): Amazon text carries <br /> tags and HTML entities."""
    text = " ".join(chunks["text"])
    assert "<br" not in text and "&amp;" not in text
    assert "great, the trackpad is laggy. Fair & square." in text
