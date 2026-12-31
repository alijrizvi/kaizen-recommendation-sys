"""Buy / Wait / Skip advice for a product (SPEC INV-17). It informs the shopper; it never decides.

    decide(gold_dir, product_ids, as_of) -> {product_id: Decision(label, reason)}

Every number comes from the governed metrics (`kaizen.semantic`) and every cutoff from SPEC;
this module only applies the rules in order. The first rule that matches wins.
"""

from __future__ import annotations

from datetime import date
from math import expm1
from pathlib import Path
from typing import Literal, NamedTuple

from kaizen import semantic
from kaizen._duck import gold_connection
from kaizen.spec import invariant_params

__all__ = ["Decision", "Label", "decide"]

Label = Literal["Strong Buy", "Buy", "Wait", "Skip"]
_METRICS = ("bayesian_rating", "avg_rating", "rating_trend", "momentum", "new_launches")


class Decision(NamedTuple):
    label: Label
    reason: str


def _recent_rating(avg: dict, trend: dict | None) -> float | None:
    """Average rating of the last 90 days, recovered from two governed metrics.

    avg = (recent * recent_n + earlier * earlier_n) / n and trend = recent - earlier,
    so recent = avg + trend * earlier_n / n. None when there are too few recent reviews.
    """
    if trend is None:
        return None
    return avg["value"] + trend["value"] * (avg["n"] - trend["n"]) / avg["n"]


def _apply(flagged: bool, m: dict[str, dict | None], rules: dict) -> Decision:
    fair, avg, trend, momentum = (m[k] for k in ("bayesian_rating", "avg_rating", "rating_trend", "momentum"))
    if flagged:
        return Decision("Skip", "Suspicious listing")
    if fair and round(fair["value"], 6) < rules["skip_below_fair_rating"]:
        return Decision("Skip", "Rated too low")
    if m["new_launches"]:
        return Decision("Wait", "Too new to judge")
    if not avg or avg["n"] < rules["min_reviews"]:
        return Decision("Wait", "Too few reviews to judge")
    if trend and round(trend["value"], 6) <= -rules["wait_rating_drop"]:
        return Decision("Wait", "Ratings are slipping")
    if momentum and round(expm1(momentum["value"]), 6) <= -rules["wait_review_drop"]:
        return Decision("Wait", "Interest is fading")
    recent = _recent_rating(avg, trend)
    if (round(avg["value"], 6) > rules["strong_buy_above_avg_rating"]
            and recent is not None and round(recent, 6) >= rules["strong_buy_min_recent_rating"]):
        return Decision("Strong Buy", "Highly rated, lately too")
    return Decision("Buy", "Well rated and steady")


def decide(gold_dir: Path | str, product_ids: list[str], as_of: date) -> dict[str, Decision]:
    """Advice for each product, using only reviews before ``as_of``."""
    values = semantic.metric_values(Path(gold_dir), _METRICS, product_ids, as_of)
    con = gold_connection(Path(gold_dir), ("dim_product",))
    flagged = {row[0] for row in con.execute(
        "SELECT product_id FROM gold.dim_product WHERE is_flagged AND product_id IN (SELECT unnest($ids))",
        {"ids": product_ids}).fetchall()}
    con.close()
    rules = invariant_params("INV-17")
    return {pid: _apply(pid in flagged, {k: values[k].get(pid) for k in _METRICS}, rules) for pid in product_ids}
