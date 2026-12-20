from __future__ import annotations

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

FEATURES = [
    "log_reviews",        # volume
    "unverified_share",   # share of reviews without a verified purchase
    "five_star_share",    # rating inflation
    "rating_std",         # real products get mixed ratings; fake ones are uniform
    "one_time_share",     # share of reviewers who never reviewed anything else
    "max_day_share",      # burstiness: largest single day / all reviews
    "log_price_ratio",    # price vs category median (0 = typical, very negative = too cheap)
]

_FEATURE_SQL = """
WITH products AS (
    SELECT product_id, category, price, is_synthetic
    FROM read_parquet('{silver}/products.parquet')
    WHERE is_valid AND category <> 'UNKNOWN'
),
reviews AS (
    SELECT r.product_id, r.user_id, r.rating, r.verified, CAST(r.review_ts AS DATE) AS day
    FROM read_parquet('{silver}/reviews.parquet') AS r
    JOIN products USING (product_id)
),
user_counts AS (SELECT user_id, count(*) AS n_user FROM reviews GROUP BY 1),
daily AS (
    SELECT product_id, max(n) AS max_day
    FROM (SELECT product_id, day, count(*) AS n FROM reviews GROUP BY 1, 2)
    GROUP BY 1
),
medians AS (
    SELECT category, median(price) AS median_price
    FROM products WHERE price IS NOT NULL AND price > 0 GROUP BY 1
)
SELECT
    p.product_id,
    p.is_synthetic,
    count(*)                                                    AS n_reviews,
    ln(1 + count(*))                                            AS log_reviews,
    avg(CASE WHEN r.verified THEN 0.0 ELSE 1.0 END)             AS unverified_share,
    avg(CASE WHEN r.rating = 5 THEN 1.0 ELSE 0.0 END)           AS five_star_share,
    coalesce(stddev_pop(r.rating), 0.0)                         AS rating_std,
    avg(CASE WHEN u.n_user = 1 THEN 1.0 ELSE 0.0 END)           AS one_time_share,
    any_value(d.max_day) / count(*)                             AS max_day_share,
    coalesce(ln(any_value(p.price) / any_value(m.median_price)), 0.0) AS log_price_ratio
FROM products AS p
JOIN reviews AS r USING (product_id)
JOIN user_counts AS u USING (user_id)
JOIN daily AS d USING (product_id)
LEFT JOIN medians AS m USING (category)
GROUP BY p.product_id, p.is_synthetic
"""


def product_features(silver_dir: Path) -> pd.DataFrame:
    """One row per reviewed, valid, mapped product with the FEATURES columns."""
    df = duckdb.sql(_FEATURE_SQL.format(silver=silver_dir)).df()
    df[FEATURES] = df[FEATURES].astype(float).fillna(0.0)
    return df.sort_values("product_id", ignore_index=True)


def score_products(
    silver_dir: Path,
    min_reviews: int = 10,
    contamination: float = 0.02,
    seed: int = 42,
) -> pd.DataFrame:
    """Score products with an Isolation Forest and write ``anomaly_scores.parquet`` to Silver.

    - Products with fewer than ``min_reviews`` reviews are not scored: their shares are too
      noisy (2 unverified 5-stars would look like fraud). The rules still apply to them.
    - The forest learns "normal" from real products only (INV-08); synthetic rows (injected
      attacks) are scored but never learned from. ``contamination`` is the flag budget: the
      share of real products allowed above the threshold (SPEC INV-12 forest_flag_share).
      A lake with only synthetic rows has nothing real to learn from, so it fits on all.
    """
    feats = product_features(Path(silver_dir))
    feats = feats[feats["n_reviews"] >= min_reviews].reset_index(drop=True)
    out = feats[["product_id", "is_synthetic", "n_reviews"]].copy()
    out["anomaly_score"] = np.nan
    out["is_outlier"] = False
    if len(feats) >= 2:
        real = ~feats["is_synthetic"]
        fit_rows = feats[real] if real.any() else feats
        forest = IsolationForest(n_estimators=300, contamination=contamination, random_state=seed)
        forest.fit(fit_rows[FEATURES].to_numpy())
        x = feats[FEATURES].to_numpy()
        out["anomaly_score"] = -forest.score_samples(x)   # higher = more unusual
        out["is_outlier"] = forest.predict(x) == -1
    con = duckdb.connect()
    con.register("scores", out)
    con.execute(f"COPY scores TO '{Path(silver_dir) / 'anomaly_scores.parquet'}' (FORMAT parquet)")
    return out
