"""LanceDB index: vectors + full-text index, searched together (hybrid), filtered first.

Hybrid search: keywords catch exact terms ("charging", model names), vectors catch meaning
("died after a week" ~ "stopped working"); results are fused, then optionally reranked.
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa

from kaizen.rag._embed import Embedder

_TABLE = "review_chunks"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_FTS_SAFE = re.compile(r"[^\w\s]")


class IndexNotReady(FileNotFoundError):
    pass


class IndexBudgetExceeded(RuntimeError):
    """The first batch shows the build can't finish in time: fail fast with the measured speed."""


def fingerprint(chunks: pd.DataFrame, embedder_name: str) -> str:
    """Hash of exactly what the index holds: same chunks + same model = same index."""
    h = hashlib.sha256(embedder_name.encode())
    for cid, text in zip(chunks["chunk_id"], chunks["text"]):
        h.update(f"{cid}\x1f{text}\x1e".encode())
    return h.hexdigest()[:16]


def build_index(chunks: pd.DataFrame, index_dir: Path, embedder: Embedder, *, batch: int = 2048,
                per_product: int | None = None, budget_seconds: float | None = None) -> dict:
    """Embed and index chunks, or reuse the existing index if its fingerprint matches.
    Logs progress per batch; with a budget, stops after the first batch if the ETA exceeds it."""
    import lancedb

    start = time.perf_counter()
    index_dir = Path(index_dir)
    fp = fingerprint(chunks, embedder.name)
    manifest_path = index_dir / "manifest.json"
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text())
        if old.get("fingerprint") == fp:
            print(f"review index unchanged ({fp}); reusing {old['chunks']} chunks", file=sys.stderr)
            return {**old, "reused": True}
    index_dir.mkdir(parents=True, exist_ok=True)
    texts = chunks["text"].tolist()
    vectors: list = []
    for i in range(0, len(texts), batch):                       # flat memory as data grows
        vectors.extend(embedder.embed(texts[i:i + batch]))
        elapsed = time.perf_counter() - start
        rate = len(vectors) / max(elapsed, 1e-9)
        eta = (len(texts) - len(vectors)) / rate
        print(f"embedded {len(vectors):,}/{len(texts):,} ({rate:.0f} chunks/s, ETA {eta / 60:.1f} min)",
              file=sys.stderr, flush=True)
        if budget_seconds is not None and elapsed + eta > budget_seconds and len(vectors) < len(texts):
            raise IndexBudgetExceeded(f"{rate:.0f} chunks/s: {len(texts):,} chunks need ~{(elapsed + eta) / 60:.0f} "
                                      f"min, budget {budget_seconds / 60:.0f} min. Reduce per_product or chunk size.")
    embed_seconds = time.perf_counter() - start
    dim = len(vectors[0]) if vectors else 0
    table = pa.Table.from_pandas(chunks, preserve_index=False).append_column(
        "vector", pa.array(vectors, type=pa.list_(pa.float32(), dim)))
    db = lancedb.connect(str(index_dir))
    tbl = db.create_table(_TABLE, data=table, mode="overwrite")
    from lancedb.index import FTS

    tbl.create_index("text", config=FTS(), replace=True)   # keyword index
    manifest = {"embed_model": embedder.name, "dim": dim, "chunks": len(chunks), "fingerprint": fp,
                "products": int(chunks["product_id"].nunique()) if len(chunks) else 0,
                "per_product": per_product, "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "embed_seconds": round(embed_seconds, 1), "total_seconds": round(time.perf_counter() - start, 1)}
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return {**manifest, "reused": False}


class Retriever:
    def __init__(self, index_dir: Path, *, embedder: Embedder, reranker=None, candidates: int = 20):
        self.index_dir = Path(index_dir)
        self.embedder, self.reranker, self.candidates = embedder, reranker, candidates
        self._tbl = None

    @property
    def manifest(self) -> dict:
        path = self.index_dir / "manifest.json"
        if not path.exists():
            raise IndexNotReady(f"No review index at {self.index_dir}; build it with scripts/build_review_index.py.")
        return json.loads(path.read_text())

    def _table(self):
        if self._tbl is None:
            import lancedb

            self.manifest                                       # raises if missing
            self._tbl = lancedb.connect(str(self.index_dir)).open_table(_TABLE)
        return self._tbl

    def search(self, query: str, *, product_id: str | None = None, category: str | None = None,
               k: int = 5) -> list[dict]:
        where = ["is_synthetic = false"]                         # INV-08, defence in depth
        if product_id is not None:
            if not _ID.match(product_id):
                return []
            where.append(f"product_id = '{product_id}'")
        if category is not None:
            where.append("category = '{}'".format(category.replace("'", "''")))
        tbl = self._table()
        keywords = _FTS_SAFE.sub(" ", query).strip() or query
        rows = (tbl.search(query_type="hybrid").vector(self.embedder.embed_query(query)).text(keywords)
                .where(" AND ".join(where), prefilter=True)
                .limit(self.candidates if self.reranker else k).to_list())
        if self.reranker and rows:
            scores = self.reranker.score(query, [r["text"] for r in rows])
            rows = [r for _, r in sorted(zip(scores, rows), key=lambda p: -p[0])]
        keep = ("chunk_id", "product_id", "category", "rating", "verified", "review_date", "text")
        return [{c: r[c] for c in keep} for r in rows[:k]]


def retrieval_hit_rate(retriever: Retriever, chunks: pd.DataFrame, *, n: int = 200, k: int = 5,
                       seed: int = 42) -> dict:
    """Known-answer retrieval check: query with 8 words from a chunk; is that chunk in the top k?"""
    rng = random.Random(seed)
    sample = chunks.sample(n=min(n, len(chunks)), random_state=seed)
    hits, misses = 0, []
    for row in sample.itertuples(index=False):
        words = row.text.split()
        start = rng.randrange(max(1, len(words) - 8))
        found = [h["chunk_id"] for h in retriever.search(" ".join(words[start:start + 8]), k=k)]
        hits += row.chunk_id in found
        if row.chunk_id not in found:
            misses.append(row.chunk_id)
    return {"n": len(sample), "k": k, "hit_rate": round(hits / max(1, len(sample)), 3), "misses": misses[:5]}
