"""Download the Kaizen slice of Amazon Reviews '23 (Electronics), filtering while streaming.

Streams the official McAuley Lab files (several GB compressed) and keeps only:
  - products in the 4 Kaizen categories, top-N per category by rating count
  - their reviews from `history_start` onward
Output (a few hundred MB at most): <out>/meta_Electronics.jsonl.gz and <out>/Electronics.jsonl.gz

Usage:  uv run python scripts/download_amazon.py --out data/01_raw/source
Source: https://amazon-reviews-2023.github.io (cite the dataset per its terms; see docs/LEGAL.md)
"""

from __future__ import annotations

import argparse
import gzip
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from kaizen.pipeline import PipelineConfig
from kaizen.pipeline._config import UNKNOWN, map_category

# Official host (moved in 2026; the old datarepo.eng.ucsd.edu path now returns 404),
# then the Hugging Face mirror (uncompressed .jsonl) as a fallback.
UCSD = "https://mcauleylab.ucsd.edu/public_datasets/data/amazon_2023/raw"
HF = "https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/resolve/main/raw"
META_URLS = [f"{UCSD}/meta_categories/meta_Electronics.jsonl.gz", f"{HF}/meta_categories/meta_Electronics.jsonl"]
REVIEWS_URLS = [f"{UCSD}/review_categories/Electronics.jsonl.gz", f"{HF}/review_categories/Electronics.jsonl"]


def _stream(urls: list[str]):
    """Yield lines from the first URL that answers; gzip is decided by the file suffix."""
    for url in urls:
        req = urllib.request.Request(url, headers={"User-Agent": "kaizen-recsys/0.1 (portfolio research)"})
        try:
            resp = urllib.request.urlopen(req, timeout=120)
        except urllib.error.HTTPError as err:
            print(f"  {url} -> HTTP {err.code}, trying next source")
            continue
        print(f"  streaming {url}")
        with resp:
            if url.endswith(".gz"):
                with gzip.open(resp, "rt", encoding="utf-8") as fh:
                    yield from fh
            else:
                for raw in resp:
                    yield raw.decode("utf-8")
        return
    raise SystemExit(f"No source answered: {urls}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("data/01_raw/source"))
    args = parser.parse_args()
    cfg = PipelineConfig()
    args.out.mkdir(parents=True, exist_ok=True)

    print("Pass 1/2: scanning product metadata ...")
    best: dict[str, list[tuple[int, str, str]]] = {c: [] for c in cfg.taxonomy}
    for line in _stream(META_URLS):
        rec = json.loads(line)
        cat = map_category(rec.get("categories"), cfg.taxonomy)
        if cat != UNKNOWN and rec.get("parent_asin"):
            best[cat].append((int(rec.get("rating_number") or 0), rec["parent_asin"], line.strip()))
    keep: dict[str, str] = {}
    for cat, items in best.items():
        top = sorted(items, key=lambda t: (-t[0], t[1]))[: cfg.per_category_limit]
        keep.update({asin: line for _, asin, line in top})
        print(f"  {cat}: kept {len(top)} of {len(items)}")
    with gzip.open(args.out / "meta_Electronics.jsonl.gz", "wt", encoding="utf-8") as fh:
        fh.write("\n".join(keep.values()) + "\n")

    print("Pass 2/2: streaming reviews ...")
    start_ms = int(datetime.combine(cfg.history_start, datetime.min.time(), timezone.utc).timestamp() * 1000)
    kept = 0
    with gzip.open(args.out / "Electronics.jsonl.gz", "wt", encoding="utf-8") as fh:
        for line in _stream(REVIEWS_URLS):
            rec = json.loads(line)
            if rec.get("parent_asin") in keep and int(rec.get("timestamp") or 0) >= start_ms:
                fh.write(line.strip() + "\n")
                kept += 1
    print(f"Done: {len(keep)} products, {kept} reviews -> {args.out}")


if __name__ == "__main__":
    main()
