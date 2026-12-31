"""Response shapes: the contract the TypeScript types are generated from (6.2)."""

from __future__ import annotations

from pydantic import BaseModel


class Health(BaseModel):
    status: str


class DemoUser(BaseModel):
    id: str                     # an alias like "shopper-1"; hashed ids never leave the server
    label: str


class DemoUsers(BaseModel):
    users: list[DemoUser]


class Pick(BaseModel):
    rank: int
    product_id: str
    product_name: str
    brand: str | None
    category: str
    price: float | None
    best_match_pct: float | None  # only when that run's calibration passed (INV-10)


class Recommendations(BaseModel):
    user: str
    as_of: str                    # every pick is dated (INV-04)
    model_version: str
    percentage_shown: bool
    picks: list[Pick]
