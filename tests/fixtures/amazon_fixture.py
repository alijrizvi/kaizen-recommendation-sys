"""Deterministic mini-dataset shaped like Amazon Reviews '23 (Electronics).

Real files are `meta_Electronics.jsonl(.gz)` and `Electronics.jsonl(.gz)`. This fixture
reproduces their fields and plants known data-quality problems so tests can prove the
pipeline handles them:

- an exact duplicate review line and a retried review with edited text (same key)
- a review with a null rating and one with rating 7 (quarantine)
- product names with stray whitespace, a "$1,249.99" string price, a "None" price,
  a European "1.249,99" price and a price range
- one unmapped category (cameras) that must not reach the Gold catalog
- a burst of 25 unverified 5-star reviews in one day (anomaly gate)
- users who mostly review within one category (so collaborative filtering has signal)
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path

CATS = {
    "tablets": ["Electronics", "Computers & Accessories", "Tablets"],
    "laptops": ["Electronics", "Computers & Accessories", "Laptops", "Traditional Laptops"],
    "audio": ["Electronics", "Headphones, Earbuds & Accessories", "Headphones"],
    "smart": ["Electronics", "Wearable Technology", "Smartwatches"],
    "camera": ["Electronics", "Camera & Photo", "Digital Cameras"],
}
PRICES = {
    "tablets": [399.99, 279.0, "$1,249.99"],
    "laptops": [899.0, "1.249,99", 649.5],
    "audio": [49.99, 199.0, "None"],
    "smart": [249.0, "$129.00 - $149.00", 3.5],  # 3.5 = suspiciously low for a smartwatch
    "camera": [599.0, 449.0, 799.0],
}
BURST_PRODUCT = "AUDIO1"


def _ms(y: int, m: int, d: int, h: int = 12) -> int:
    return int(datetime(y, m, d, h, tzinfo=timezone.utc).timestamp() * 1000)


def build_records() -> tuple[list[dict], list[dict]]:
    rng = random.Random(7)
    meta, reviews = [], []
    for cat, path in CATS.items():
        for i, price in enumerate(PRICES[cat]):
            pid = f"{cat.upper()}{i}"
            title = f"  Kaizen {cat.title()} Model {i}  " if i == 0 else f"Kaizen {cat.title()} Model {i}"
            meta.append({
                "main_category": "All Electronics", "title": title, "average_rating": 4.2,
                "rating_number": 1000 - 100 * i, "features": ["fast", "light"],
                "description": [f"A great {cat} product for students."], "price": price,
                "images": [], "videos": [], "store": f"Brand{i}", "categories": path,
                "details": {}, "parent_asin": pid, "bought_together": None,
            })
    # 40 users; each prefers one category (80% of their reviews there).
    users = [f"USER{u:02d}" for u in range(40)]
    home = {u: list(CATS)[: 4][n % 4] for n, u in enumerate(users)}
    for u in users:
        for j in range(12):
            cat = home[u] if rng.random() < 0.8 else rng.choice(list(CATS)[:4])
            pid = f"{cat.upper()}{rng.randrange(3)}"
            y = rng.choice([2020, 2021, 2021, 2022])
            ts = _ms(y, rng.randint(1, 12 if y < 2022 else 6), rng.randint(1, 28), rng.randint(0, 23))
            reviews.append({
                "rating": float(rng.choice([3, 4, 5, 5])), "title": "Good", "text": "Works well.",
                "images": [], "asin": pid, "parent_asin": pid, "user_id": u, "timestamp": ts,
                "helpful_vote": rng.randint(0, 5), "verified_purchase": True,
            })
    # Planted problems
    reviews.append(dict(reviews[0]))                                  # exact duplicate line
    retry = dict(reviews[1])                                          # same key, edited text
    retry["text"] = "Edited: works well."
    reviews.append(retry)
    reviews.append({**reviews[2], "user_id": "USERNULL", "rating": None})
    reviews.append({**reviews[3], "user_id": "USERBAD", "rating": 7.0})
    for b in range(25):                                               # review burst
        reviews.append({
            "rating": 5.0, "title": "Best ever!!!", "text": "Amazing.", "images": [],
            "asin": BURST_PRODUCT, "parent_asin": BURST_PRODUCT, "user_id": f"BOT{b:02d}",
            "timestamp": _ms(2021, 3, 14, b % 24), "helpful_vote": 0, "verified_purchase": False,
        })
    return meta, reviews


def write_fixture(source_dir: Path) -> Path:
    source_dir.mkdir(parents=True, exist_ok=True)
    meta, reviews = build_records()
    (source_dir / "meta_Electronics.jsonl").write_text("\n".join(json.dumps(r) for r in meta) + "\n")
    (source_dir / "Electronics.jsonl").write_text("\n".join(json.dumps(r) for r in reviews) + "\n")
    return source_dir
