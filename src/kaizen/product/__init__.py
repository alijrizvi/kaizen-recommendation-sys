"""Everything the product page shows (Phase 6.4), gathered from the governed sources.

    product_page(gold_dir, product_id, as_of) -> dict, or None if there is no such product

Ratings and shares come from the semantic layer, warnings from the anomaly gate and advice from
SPEC INV-17. Monthly reviews are the `review_count` measure by calendar month (clean, real rows).
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from kaizen import semantic, tools
from kaizen._duck import gold_connection
from kaizen.decision import decide

__all__ = ["product_page"]

_METRICS = ("avg_rating", "bayesian_rating", "verified_share", "price_percentile_in_category")
# the 12 whole months before as_of's month; months without reviews count as 0
_MONTHLY_SQL = """
WITH months AS (
    SELECT unnest(range(date_trunc('month', $as_of) - INTERVAL 12 MONTH, date_trunc('month', $as_of),
                        INTERVAL 1 MONTH)) AS month
),
counts AS (
    SELECT date_trunc('month', review_ts) AS month, count(*) AS reviews
    FROM gold.fact_review
    WHERE product_id = $pid AND is_clean AND NOT is_synthetic AND review_ts < $as_of
    GROUP BY 1
)
SELECT strftime(m.month, '%Y-%m') AS month, coalesce(c.reviews, 0) AS reviews
FROM months AS m LEFT JOIN counts AS c ON c.month = m.month
ORDER BY 1
"""


def _monthly_reviews(gold_dir: Path, product_id: str, as_of: date) -> list[dict]:
    con = gold_connection(gold_dir, ("fact_review",))
    params = {"pid": product_id, "as_of": datetime.combine(as_of, datetime.min.time())}
    rows = con.execute(_MONTHLY_SQL, params).fetchall()
    con.close()
    return [{"month": month, "reviews": int(n)} for month, n in rows]


def product_page(gold_dir: Path | str, product_id: str, as_of: date) -> dict | None:
    gold_dir = Path(gold_dir)
    status = tools.anomaly_status(gold_dir, {"product_id": product_id})
    if not status["ok"]:
        return None
    product = status["product"]
    metrics = semantic.metric_values(gold_dir, _METRICS, [product_id], as_of)
    found = {name: metrics[name].get(product_id) for name in _METRICS}
    value = {name: row["value"] if row else None for name, row in found.items()}
    advice = decide(gold_dir, [product_id], as_of)[product_id]
    return {
        **{k: product[k] for k in ("product_id", "product_name", "brand", "category", "price")},
        "as_of": as_of.isoformat(),
        "decision": advice.label,
        "decision_reason": advice.reason,
        "avg_rating": value["avg_rating"],
        "fair_rating": value["bayesian_rating"],
        "review_count": found["bayesian_rating"]["n"] if found["bayesian_rating"] else None,
        "verified_share": value["verified_share"],
        "price_percentile": value["price_percentile_in_category"],
        "warnings": [f["meaning"] for f in status["flags"]],
        "monthly_reviews": _monthly_reviews(gold_dir, product_id, as_of),
    }
