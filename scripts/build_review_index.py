"""Build the review RAG index from Silver text, then check it: timing, a known-answer
retrieval hit rate, and demo searches (incl. a product to investigate).

Usage:  uv run python scripts/build_review_index.py --out reports/review_index.json
        [--investigate ZIUTY]   # product name to search reviews for (default: ZIUTY)
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from kaizen import tools
from kaizen.pipeline import LakePaths
from kaizen.rag import FastEmbedder, FastReranker, HashEmbedder, Retriever, build_chunks, build_index, load_config, retrieval_hit_rate

DEMO = ["stopped working after a few weeks", "battery life", "free product in exchange for a review"]


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--investigate", default="ZIUTY")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--budget-minutes", type=float, default=85,
                        help="stop after the first batch if the build can't finish in time")
    parser.add_argument("--fake-models", action="store_true", help="hash embedder, no reranker (tests only)")
    args = parser.parse_args(argv)
    cfg, paths = load_config(), LakePaths(args.lake)
    index_dir = paths.gold / "review_index"

    t = time.perf_counter()
    chunks = build_chunks(paths.silver, paths.gold, per_product=cfg["per_product"],
                          chunk_chars=cfg["chunk_chars"], overlap=cfg["overlap"])
    chunk_seconds = time.perf_counter() - t
    embedder = HashEmbedder() if args.fake_models else FastEmbedder(cfg["embed_model"])
    manifest = build_index(chunks, index_dir, embedder, per_product=cfg["per_product"],
                           budget_seconds=args.budget_minutes * 60)

    plain = Retriever(index_dir, embedder=embedder)                  # hit rate without reranker: fast
    t = time.perf_counter()
    hit = retrieval_hit_rate(plain, chunks, n=200, k=cfg["k"])
    hit["seconds_per_query"] = round((time.perf_counter() - t) / max(1, hit["n"]), 3)

    reranked = Retriever(index_dir, embedder=embedder, candidates=cfg["candidates"],
                         reranker=None if args.fake_models else FastReranker(cfg["rerank_model"]))
    found = tools.find_products(paths.gold, {"query": args.investigate, "limit": 1})
    product = found["rows"][0] if found.get("ok") and found["rows"] else None
    demos = []
    for query in DEMO:
        t = time.perf_counter()
        res = tools.search_reviews(reranked, {"query": query, "k": 3}
                                   | ({"product_id": product["product_id"]} if product else {}))
        demos.append({"query": query, "seconds": round(time.perf_counter() - t, 2),
                      "hits": [{k: h[k] for k in ("chunk_id", "rating", "review_date", "verified")}
                               | {"text": h["text"][:240]} for h in res.get("chunks", [])]})
    report = {"manifest": manifest, "chunk_seconds": round(chunk_seconds, 1),
              "chunks_per_second": None if manifest["reused"] else round(manifest["chunks"] / max(manifest["embed_seconds"], 1e-9)),
              "self_retrieval": hit, "investigate": {"product": product, "searches": demos},
              "models": {"embed": cfg["embed_model"], "rerank": cfg["rerank_model"]}}
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    return report


if __name__ == "__main__":
    main()
