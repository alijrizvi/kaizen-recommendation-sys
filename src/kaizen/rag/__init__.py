"""Review RAG (Phase 4.5, ADR-010): what shoppers *say*, as cited evidence.

    chunks = build_chunks(silver_dir, gold_dir, per_product=30)
    build_index(chunks, gold_dir / "review_index", FastEmbedder("BAAI/bge-small-en-v1.5"))
    hits = default_retriever(gold_dir).search("battery life", product_id="B0...")

Retrieval returns evidence only; numbers always come from SQL tools (ADR-008).
"""

from __future__ import annotations

from pathlib import Path

import yaml

from kaizen.rag._chunks import build_chunks
from kaizen.rag._embed import FastEmbedder, FastReranker, HashEmbedder
from kaizen.rag._index import IndexBudgetExceeded, IndexNotReady, Retriever, build_index, retrieval_hit_rate

__all__ = ["FastEmbedder", "FastReranker", "HashEmbedder", "IndexBudgetExceeded", "IndexNotReady", "Retriever", "build_chunks",
           "build_index", "default_retriever", "load_config", "retrieval_hit_rate"]

_ROOT = Path(__file__).resolve().parents[3]


def load_config() -> dict:
    return yaml.safe_load((_ROOT / "config" / "rag.yaml").read_text())


def default_retriever(gold_dir: Path, *, rerank: bool = True) -> Retriever:
    cfg = load_config()
    return Retriever(Path(gold_dir) / "review_index", embedder=FastEmbedder(cfg["embed_model"]),
                     reranker=FastReranker(cfg["rerank_model"]) if rerank else None,
                     candidates=cfg["candidates"])
