-- Anomaly gate (rules v1, ADR-011 row level) + Gold star schema.
-- Isolation Forest outliers (kaizen.anomaly, written to Silver as anomaly_scores.parquet) are merged in.
CREATE OR REPLACE TEMP TABLE _products AS
SELECT * FROM read_parquet('__SILVER__/products.parquet')
WHERE is_valid AND category <> 'UNKNOWN';

CREATE OR REPLACE TEMP TABLE _reviews AS
SELECT r.* FROM read_parquet('__SILVER__/reviews.parquet') AS r
JOIN _products AS p USING (product_id);

-- Rule 1: review bursts = many reviews for one product in one day, mostly unverified.
CREATE OR REPLACE TEMP TABLE _burst_days AS
SELECT
    product_id,
    CAST(review_ts AS DATE)                                  AS day,
    count(*)                                                 AS n_reviews,
    avg(CASE WHEN verified THEN 1.0 ELSE 0.0 END)            AS verified_share
FROM _reviews
GROUP BY 1, 2
HAVING count(*) >= __BURST_MIN__
   AND avg(CASE WHEN verified THEN 1.0 ELSE 0.0 END) < __BURST_SHARE__;

-- Rule 2: suspiciously low price vs the category median (possible scam listing).
CREATE OR REPLACE TEMP TABLE _flags AS
SELECT product_id, 'review_burst' AS reason, CAST(max(n_reviews) AS DOUBLE) AS score, min(day) AS flagged_on
FROM _burst_days GROUP BY 1
UNION ALL
SELECT p.product_id, 'suspicious_low_price', CAST(round(p.price / m.median_price, 4) AS DOUBLE), NULL
FROM _products AS p
JOIN (SELECT category, median(price) AS median_price FROM _products WHERE price IS NOT NULL GROUP BY 1) AS m
    USING (category)
WHERE p.price IS NOT NULL AND p.price < m.median_price * __LOW_PRICE__
UNION ALL
-- Rule 3: Isolation Forest outlier (unusual combination of review and price features).
SELECT product_id, 'isolation_forest', CAST(round(anomaly_score, 4) AS DOUBLE), NULL
FROM read_parquet('__SILVER__/anomaly_scores.parquet')
WHERE is_outlier;

COPY (
    SELECT
        product_id, product_name, brand, category, price, price_status,
        CASE
            WHEN price IS NULL THEN 'UNKNOWN'
            ELSE CASE ntile(3) OVER (PARTITION BY category, price IS NULL ORDER BY price)
                     WHEN 1 THEN 'budget' WHEN 2 THEN 'mid' ELSE 'premium' END
        END AS price_tier,
        average_rating, rating_number,
        product_id IN (SELECT product_id FROM _flags) AS is_flagged
    FROM _products
) TO '__GOLD__/dim_product.parquet' (FORMAT parquet);

COPY (
    SELECT user_id, CAST(min(review_ts) AS DATE) AS first_seen_date
    FROM _reviews GROUP BY 1
) TO '__GOLD__/dim_user.parquet' (FORMAT parquet);

COPY (
    SELECT DISTINCT
        CAST(strftime(review_ts, '%Y%m%d') AS INTEGER) AS date_id,
        CAST(review_ts AS DATE)                        AS date,
        strftime(review_ts, '%G-W%V')                  AS iso_week,
        month(review_ts)                               AS month,
        dayname(review_ts)                             AS day_of_week
    FROM _reviews
) TO '__GOLD__/dim_date.parquet' (FORMAT parquet);

-- Grain: one row per review.
COPY (
    SELECT
        r.review_id, r.product_id, r.user_id,
        CAST(strftime(r.review_ts, '%Y%m%d') AS INTEGER) AS date_id,
        r.review_ts, r.rating, r.verified, r.helpful_vote,
        NOT (b.product_id IS NOT NULL AND NOT r.verified) AS is_clean,
        r.is_synthetic
    FROM _reviews AS r
    LEFT JOIN _burst_days AS b
        ON r.product_id = b.product_id AND CAST(r.review_ts AS DATE) = b.day
) TO '__GOLD__/fact_review.parquet' (FORMAT parquet);

COPY (SELECT * FROM _flags) TO '__GOLD__/fact_anomaly_flag.parquet' (FORMAT parquet);
