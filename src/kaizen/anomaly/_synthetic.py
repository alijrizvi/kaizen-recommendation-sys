"""Synthetic attack scenario with known ground truth (ADR-009, SPEC INV-08 and INV-12).

Writes Amazon '23-shaped ``meta_Electronics.jsonl`` and ``Electronics.jsonl``. The clean
background stands in for the real catalog, so it carries no ``is_synthetic`` field (exactly
like real rows when attacks are injected into real data); only the injected attacks carry
``"is_synthetic": true``. Scenario lakes live in temporary folders, never in ``data/``.
Three attack types are planted:

- ``review_burst``: organic history plus a 2-day flood of unverified 5-star reviews from
  throwaway accounts (what the burst rule targets).
- ``scam_price``: a listing priced far below its category, with polarised ratings.
- ``rating_drip``: a slow, steady stream of mostly 5-star reviews (some 4-stars), mostly from
  one-time accounts, half verified, spread over months, so no single day looks like a burst
  (what rules miss). Deliberately subtle so the test actually challenges the detector.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

_CATEGORIES = {
    "Tablets & E-readers": (["Electronics", "Computers & Accessories", "Tablets"], 300.0),
    "Laptops & Accessories": (["Electronics", "Computers & Accessories", "Laptops"], 800.0),
    "Headphones & Audio": (["Electronics", "Headphones, Earbuds & Accessories", "Headphones"], 100.0),
    "Smart Home & Wearables": (["Electronics", "Wearable Technology", "Smartwatches"], 200.0),
}
_START = datetime(2020, 1, 1, tzinfo=timezone.utc)
_SPAN_DAYS = 3 * 365


def _ms(t: datetime) -> int:
    return int(t.timestamp() * 1000)


class _Writer:
    def __init__(self, rng: np.random.Generator) -> None:
        self.rng = rng
        self.meta: list[dict] = []
        self.reviews: list[dict] = []
        self.pool = [f"SYN_USER_{i:05d}" for i in range(4000)]
        # Heavy-tailed activity: a few regular reviewers, a long tail of occasional ones.
        weights = 1 / np.arange(1, len(self.pool) + 1) ** 0.8
        self.pool_p = weights / weights.sum()
        self.one_time = 0

    def product(self, pid: str, category: str, price: float, n_reviews: int) -> None:
        path, _ = _CATEGORIES[category]
        self.synthetic = not pid.startswith("SYNCLEAN")
        self.meta.append({
            "main_category": "All Electronics", "title": f"Synthetic {category} {pid}",
            "average_rating": None, "rating_number": n_reviews, "features": [], "description": [],
            "price": round(price, 2), "images": [], "videos": [], "store": f"SynBrand{pid[-2:]}",
            "categories": path, "details": {}, "parent_asin": pid, "bought_together": None,
            **({"is_synthetic": True} if self.synthetic else {}),
        })

    def review(self, pid: str, user: str, t: datetime, rating: int, verified: bool) -> None:
        self.reviews.append({
            "rating": float(rating), "title": "Review", "text": "Synthetic review.", "images": [],
            "asin": pid, "parent_asin": pid, "user_id": user, "timestamp": _ms(t),
            "helpful_vote": int(self.rng.poisson(1)), "verified_purchase": bool(verified),
            **({"is_synthetic": True} if self.synthetic else {}),
        })

    def throwaway(self) -> str:
        self.one_time += 1
        return f"SYN_ONETIME_{self.one_time:06d}"

    def organic(self, pid: str, n: int, quality: float) -> None:
        """Ordinary reviews: spread over three years, mostly verified, mixed ratings."""
        rng = self.rng
        verified_rate = rng.uniform(0.75, 0.95)
        probs = np.array([0.06, 0.05, 0.12, 0.30, 0.47]) * np.array([1.6 - quality, 1.3 - quality / 2, 1, 1, 0.6 + quality])
        probs /= probs.sum()
        for _ in range(n):
            user = self.pool[rng.choice(len(self.pool), p=self.pool_p)] if rng.random() < 0.7 else self.throwaway()
            t = _START + timedelta(days=float(rng.uniform(0, _SPAN_DAYS)), hours=float(rng.uniform(0, 24)))
            self.review(pid, user, t, int(rng.choice(5, p=probs)) + 1, rng.random() < verified_rate)


def write_attack_scenario(source_dir: Path, n_clean: int = 240, n_per_attack: int = 6, seed: int = 0) -> dict[str, str]:
    """Write a synthetic source folder; return ``{product_id: attack_type}`` for attacked products."""
    rng = np.random.default_rng(seed)
    w = _Writer(rng)
    names = list(_CATEGORIES)
    labels: dict[str, str] = {}

    for i in range(n_clean):
        category = names[i % len(names)]
        n = int(np.clip(rng.lognormal(4.0, 0.7), 12, 400))
        w.product(f"SYNCLEAN{i:04d}", category, _CATEGORIES[category][1] * rng.lognormal(0, 0.35), n)
        w.organic(f"SYNCLEAN{i:04d}", n, quality=rng.uniform(0.2, 0.9))

    for i in range(n_per_attack):
        category = names[i % len(names)]
        median = _CATEGORIES[category][1]

        pid = f"SYNBURST{i:03d}"
        n_org, n_burst = int(rng.integers(30, 80)), int(rng.integers(35, 70))
        w.product(pid, category, median * rng.lognormal(0, 0.3), n_org + n_burst)
        w.organic(pid, n_org, quality=0.4)
        day = _START + timedelta(days=float(rng.uniform(200, _SPAN_DAYS - 10)))
        for _ in range(n_burst):
            t = day + timedelta(hours=float(rng.uniform(0, 48)))
            w.review(pid, w.throwaway(), t, 5, rng.random() < 0.1)
        labels[pid] = "review_burst"

        pid = f"SYNSCAM{i:03d}"
        n = int(rng.integers(15, 40))
        w.product(pid, category, median * rng.uniform(0.05, 0.15), n)
        for _ in range(n):
            t = _START + timedelta(days=float(rng.uniform(0, _SPAN_DAYS)))
            w.review(pid, w.throwaway(), t, 5 if rng.random() < 0.6 else 1, rng.random() < 0.3)
        labels[pid] = "scam_price"

        pid = f"SYNDRIP{i:03d}"
        n = int(rng.integers(40, 90))
        w.product(pid, category, median * rng.lognormal(0, 0.3), n)
        start = _START + timedelta(days=float(rng.uniform(0, 400)))
        for _ in range(n):  # about one review every few days for months, deliberately subtle
            t = start + timedelta(days=float(rng.uniform(0, 300)), hours=float(rng.uniform(0, 24)))
            user = w.throwaway() if rng.random() < 0.75 else w.pool[rng.choice(len(w.pool), p=w.pool_p)]
            w.review(pid, user, t, 5 if rng.random() < 0.85 else 4, rng.random() < 0.5)
        labels[pid] = "rating_drip"

    source_dir = Path(source_dir)
    source_dir.mkdir(parents=True, exist_ok=True)
    (source_dir / "meta_Electronics.jsonl").write_text("\n".join(json.dumps(r) for r in w.meta) + "\n")
    (source_dir / "Electronics.jsonl").write_text("\n".join(json.dumps(r) for r in w.reviews) + "\n")
    return labels
