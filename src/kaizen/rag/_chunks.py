"""Silver review text -> retrieval chunks (DATA_ENGINEERING_STANDARDS §5).

Per product, the `per_product` most helpful reviews (newest breaks ties) of catalog products
only; synthetic and empty reviews are skipped (INV-08), PII is masked (INV-05), user ids are
dropped. HTML is stripped. Long reviews are split on word boundaries with overlap so a sentence cut at the
edge still appears whole in the next chunk. Chunk ids are hashes, so rebuilds are idempotent.
"""

from __future__ import annotations

import hashlib
import html
import re
from pathlib import Path

import duckdb
import pandas as pd

from kaizen._pii import mask_pii

_SQL = """
WITH catalog AS (
    SELECT product_id, category FROM read_parquet($gold)
),
ranked AS (
    SELECT r.review_id, r.product_id, c.category, r.review_ts, r.rating, r.verified, r.helpful_vote,
           trim(coalesce(r.review_title, '')) AS title, trim(r.review_text) AS body
    FROM read_parquet($silver) AS r
    JOIN catalog AS c USING (product_id)                       -- catalog products only
    WHERE r.is_valid AND NOT r.is_synthetic                    -- INV-08
      AND length(trim(coalesce(r.review_text, ''))) > 0
    QUALIFY row_number() OVER (PARTITION BY r.product_id
                               ORDER BY r.helpful_vote DESC, r.review_ts DESC, r.review_id) <= $per_product
)
SELECT * FROM ranked ORDER BY product_id, helpful_vote DESC, review_ts DESC, review_id
"""


_TAG = re.compile(r"<[^>]+>")


def _clean(text: str) -> str:
    """Amazon review text carries HTML (<br />, &amp;): drop tags, decode entities, tidy spaces."""
    return " ".join(html.unescape(_TAG.sub(" ", text)).split()).replace(" ,", ",").replace(" .", ".")


def _split(text: str, size: int, overlap: int) -> list[str]:
    words = text.split()
    parts, start = [], 0
    while start < len(words):
        end, length = start, 0
        while end < len(words) and length + len(words[end]) + (end > start) <= size:
            length += len(words[end]) + (end > start)
            end += 1
        end = max(end, start + 1)                               # one giant "word": take it, truncated
        parts.append(" ".join(words[start:end])[:size])
        if end >= len(words):
            break
        back, kept = end, 0
        while back > start + 1 and kept + len(words[back - 1]) + 1 <= overlap:
            back -= 1
            kept += len(words[back]) + 1
        start = back
    return parts


def build_chunks(silver_dir: Path, gold_dir: Path, *, per_product: int = 30,
                 chunk_chars: int = 1200, overlap: int = 200) -> pd.DataFrame:
    con = duckdb.connect()
    reviews = con.execute(_SQL, {"silver": str(Path(silver_dir) / "reviews.parquet"),
                                 "gold": str(Path(gold_dir) / "dim_product.parquet"),
                                 "per_product": per_product}).df()
    con.close()
    rows = []
    for r in reviews.itertuples(index=False):
        title, body = _clean(r.title), _clean(r.body)
        if not body:                                             # e.g. a review that was only "<br />"
            continue
        text = mask_pii(f"{title}. {body}" if title else body)
        for i, part in enumerate(_split(text, chunk_chars, overlap)):
            rows.append({
                "chunk_id": hashlib.sha256(f"{r.review_id}:{i}".encode()).hexdigest()[:12],
                "review_id": r.review_id, "product_id": r.product_id, "category": r.category,
                "review_date": pd.Timestamp(r.review_ts).date().isoformat(), "rating": float(r.rating),
                "verified": bool(r.verified), "helpful_vote": int(r.helpful_vote), "part": i,
                "is_synthetic": False, "text": part,
            })
    return pd.DataFrame(rows)
