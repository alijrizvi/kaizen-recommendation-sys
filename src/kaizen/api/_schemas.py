"""Response shapes: the contract the TypeScript types are generated from (6.2)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from kaizen.decision import Label


class Health(BaseModel):
    status: str


class DemoUser(BaseModel):
    id: str                     # an alias like "shopper-1"; hashed ids never leave the server
    label: str


class DemoUsers(BaseModel):
    users: list[DemoUser]


class Pick(BaseModel):
    rank: int                     # position shown: the model's order, with Skips last (INV-17)
    product_id: str
    product_name: str
    brand: str | None
    category: str
    price: float | None
    best_match_pct: float | None  # only when that run's calibration passed (INV-10)
    decision: Label               # advice, not a verdict (INV-17)
    decision_reason: str


class Recommendations(BaseModel):
    user: str
    as_of: str                    # every pick is dated (INV-04)
    model_version: str
    percentage_shown: bool
    picks: list[Pick]


class MonthlyReviews(BaseModel):
    month: str                    # "2022-12"
    reviews: int


class ProductPage(BaseModel):
    product_id: str
    product_name: str
    brand: str | None
    category: str
    price: float | None
    as_of: str                    # dates the price and every number below (INV-04)
    decision: Label               # advice, not a verdict (INV-17)
    decision_reason: str
    avg_rating: float | None      # exact, never a rounded star display; None = too few reviews
    fair_rating: float | None     # bayesian_rating
    review_count: int | None
    verified_share: float | None  # 0-1
    price_percentile: float | None  # 0 = cheapest in its category, 100 = priciest
    warnings: list[str]           # why the anomaly gate flagged it, if it did
    monthly_reviews: list[MonthlyReviews]


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=3, max_length=500)
    user: str | None = Field(None, max_length=40)   # a demo alias such as "shopper-1"


class AskAnswer(BaseModel):
    answer: str
    blocked: bool                 # true = the draft's numbers failed the audit, so only verified rows are shown
    sources: list[str]            # the governed metrics and tools behind the answer
    cost_usd: float
    free_used: float              # 0-1: share of this visitor's free allowance used (INV-18)


class Allowance(BaseModel):
    free_available: bool
    free_used: float
