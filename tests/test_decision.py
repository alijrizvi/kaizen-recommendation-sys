"""INV-17: the Buy / Wait / Skip advice. Cutoffs live in SPEC; numbers come from the semantic layer."""

from __future__ import annotations

from datetime import date, timedelta

import duckdb
import pandas as pd
import pytest

from kaizen.decision import decide
from kaizen.spec import invariant_params

AS_OF = date(2022, 6, 30)

# product: [(days before as_of, rating, how many reviews)]; windows: recent < 90 days < previous < 180 days
PRODUCTS = {
    "strong": [(200, 5, 30), (120, 5, 10), (30, 5, 12)],
    "avg_exactly_4_5": [(200, 5, 15), (200, 4, 15), (120, 5, 5), (120, 4, 5), (30, 5, 6), (30, 4, 6)],
    "great_but_no_recent": [(400, 5, 40)],
    "low": [(200, 3, 30), (120, 3, 10), (30, 3, 12)],
    "exactly_3_5": [(200, 3, 15), (200, 4, 15), (120, 3, 5), (120, 4, 5), (30, 3, 6), (30, 4, 6)],
    "flagged": [(200, 5, 30), (120, 5, 10), (30, 5, 12)],
    "launch": [(60, 5, 30)],
    "few": [(200, 5, 10), (30, 5, 9)],
    "slipping_exactly_half": [(200, 5, 10), (200, 4, 10), (120, 5, 5), (120, 4, 5), (30, 4, 12)],
    "slipping_a_little": [(200, 5, 15), (120, 5, 10), (30, 5, 8), (30, 4, 4)],
    "recent_4_4": [(200, 5, 32), (200, 4, 8), (30, 5, 4), (30, 4, 6)],
    "recent_exactly_4_5": [(200, 5, 32), (200, 4, 8), (30, 5, 5), (30, 4, 5)],
    "halved": [(200, 5, 30), (120, 5, 19), (30, 5, 9)],
    "future_reviews": [(200, 5, 30), (120, 5, 10), (30, 5, 12), (-5, 1, 500)],
}


@pytest.fixture(scope="module")
def gold(tmp_path_factory):
    path = tmp_path_factory.mktemp("decision")
    # one category per product, so the fair rating equals the product's own average
    products = pd.DataFrame([{"product_id": p, "product_name": p, "category": p, "brand": "B", "price": 10.0,
                              "price_tier": "mid", "is_flagged": p == "flagged"} for p in PRODUCTS])
    reviews = pd.DataFrame([
        {"product_id": p, "rating": float(rating), "is_clean": True, "is_synthetic": False, "verified": True,
         "review_ts": pd.Timestamp(AS_OF - timedelta(days=days))}
        for p, groups in PRODUCTS.items() for days, rating, n in groups for _ in range(n)])
    con = duckdb.connect()
    for name, df in {"dim_product": products, "fact_review": reviews}.items():
        con.register(name, df)
        con.execute(f"COPY {name} TO '{path / name}.parquet' (FORMAT parquet)")
    return path


@pytest.mark.parametrize(("product", "label", "reason"), [
    ("strong", "Strong Buy", "Highly rated, lately too"),
    ("avg_exactly_4_5", "Buy", "Well rated and steady"),            # must be ABOVE 4.5
    ("great_but_no_recent", "Buy", "Well rated and steady"),        # no recent ratings, so never "Strong"
    ("low", "Skip", "Rated too low"),
    ("exactly_3_5", "Buy", "Well rated and steady"),                # only BELOW 3.5 is skipped
    ("flagged", "Skip", "Suspicious listing"),
    ("launch", "Wait", "Too new to judge"),
    ("few", "Wait", "Too few reviews to judge"),
    ("slipping_exactly_half", "Wait", "Ratings are slipping"),      # down 0.5 or more
    ("slipping_a_little", "Strong Buy", "Highly rated, lately too"),
    ("recent_4_4", "Buy", "Well rated and steady"),                 # great overall, less so lately
    ("recent_exactly_4_5", "Strong Buy", "Highly rated, lately too"),
    ("halved", "Wait", "Interest is fading"),
    ("future_reviews", "Strong Buy", "Highly rated, lately too"),   # later reviews are never used (INV-06)
])
def test_label_and_reason(gold, product, label, reason):
    assert decide(gold, [product], AS_OF)[product] == (label, reason)


def test_many_products_at_once_match_one_at_a_time(gold):
    together = decide(gold, list(PRODUCTS), AS_OF)
    assert together == {p: decide(gold, [p], AS_OF)[p] for p in PRODUCTS}


def test_a_product_without_reviews_is_never_a_buy(gold):
    assert decide(gold, ["unknown"], AS_OF)["unknown"].label == "Wait"


def test_owner_approved_cutoffs():
    assert invariant_params("INV-17") == {
        "skip_below_fair_rating": 3.5, "min_reviews": 20, "wait_rating_drop": 0.5, "wait_review_drop": 0.5,
        "strong_buy_above_avg_rating": 4.5, "strong_buy_min_recent_rating": 4.5}
