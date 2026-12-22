from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

# Kaizen v1 taxonomy (ADR-009 scope). First match wins, so more specific groups come first.
# Matching is case-insensitive "contains" on each level of the Amazon category path.
DEFAULT_TAXONOMY: dict[str, tuple[str, ...]] = {
    "Tablets & E-readers": ("tablet", "ebook reader", "e-reader", "kindle", "digital notepad"),
    "Laptops & Accessories": ("laptop", "notebook computer", "chromebook"),
    "Headphones & Audio": ("headphone", "earbud", "portable audio", "speaker", "soundbar"),
    "Smart Home & Wearables": ("smart home", "wearable", "smartwatch", "fitness tracker"),
}
UNKNOWN = "UNKNOWN"

# Listings that are not electronics even when a keyword matches (e.g. "Kindle Store" contains
# "kindle"). Matched against WHOLE category levels, never substrings: "books" must not remove
# "Chromebooks" or notebook computers. Found on real data: Kindle novels leaked into
# Tablets & E-readers (slice 4.2).
EXCLUDED_LEVELS = frozenset({
    "books", "kindle store", "kindle ebooks", "audible books & originals", "magazine subscriptions",
    "movies & tv", "cds & vinyl", "digital music", "prime video",
})
EXCLUDED_MAIN_CATEGORIES = frozenset({
    "Books", "Kindle Store", "Audible Audiobooks", "Magazine Subscriptions", "Movies & TV",
    "CDs & Vinyl", "Digital Music", "Prime Video",
})


@dataclass(frozen=True)
class PipelineConfig:
    meta_file: str = "meta_Electronics.jsonl"
    reviews_file: str = "Electronics.jsonl"
    per_category_limit: int = 700          # 4 categories x 700 = ~2,800 products
    history_start: date = date(2019, 1, 1)  # reviews before this are never loaded
    burst_min_reviews: int = 20            # anomaly gate: reviews/product/day
    burst_max_verified_share: float = 0.3
    low_price_ratio: float = 0.25          # anomaly gate: price < ratio x category median
    iforest_min_reviews: int = 10          # anomaly gate: fewer reviews -> not scored (too noisy)
    iforest_contamination: float | None = None  # None = SPEC INV-12 forest_flag_share
    iforest_seed: int = 42
    taxonomy: dict[str, tuple[str, ...]] = field(default_factory=lambda: dict(DEFAULT_TAXONOMY))


@dataclass(frozen=True)
class LakePaths:
    root: Path

    @property
    def bronze(self) -> Path:
        return self.root / "01_raw" / "amazon"

    @property
    def silver(self) -> Path:
        return self.root / "02_interim"

    @property
    def gold(self) -> Path:
        return self.root / "03_processed"

    @property
    def state_file(self) -> Path:
        return self.bronze / "_state.json"


@dataclass(frozen=True)
class RunReport:
    run_id: str
    bronze_new_products: int
    bronze_new_reviews: int
    silver_products: int
    silver_reviews: int
    quarantined: int
    flagged_products: int
    gold_products: int
    gold_reviews: int


def map_category(path: list[str] | None, taxonomy: dict[str, tuple[str, ...]]) -> str:
    """Map an Amazon category path to one Kaizen category (or UNKNOWN)."""
    levels = [str(p).strip().lower() for p in (path or [])]
    if any(level in EXCLUDED_LEVELS for level in levels):
        return UNKNOWN
    for name, keywords in taxonomy.items():
        if any(k in level for k in keywords for level in levels):
            return name
    return UNKNOWN


def listing_category(rec: dict, taxonomy: dict[str, tuple[str, ...]]) -> str:
    """Kaizen category for a raw Amazon meta record, or UNKNOWN if it isn't an electronics listing."""
    if str(rec.get("main_category") or "").strip() in EXCLUDED_MAIN_CATEGORIES:
        return UNKNOWN
    return map_category(rec.get("categories"), taxonomy)
