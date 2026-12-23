-- Log ratio of reviews in the last 90 days vs the 90 days before (established products:
-- at least $min_previous reviews in the previous window; launches live in new_launches).
WITH p AS (
    SELECT * FROM gold.dim_product AS p
    WHERE NOT p.is_flagged /*FILTER*/
),
windowed AS (
    SELECT r.product_id,
           count(*) FILTER (WHERE r.review_ts >= date_add($as_of, INTERVAL '-90 days')) AS recent,
           count(*) FILTER (WHERE r.review_ts <  date_add($as_of, INTERVAL '-90 days')) AS previous
    FROM gold.fact_review AS r
    JOIN p USING (product_id)
    WHERE r.is_clean AND NOT r.is_synthetic
      AND r.review_ts >= date_add($as_of, INTERVAL '-180 days')
      AND r.review_ts <  $as_of
    GROUP BY r.product_id
)
SELECT p.product_id, p.product_name, p.category, p.brand, CAST(p.price AS DOUBLE) AS price,
       ln(1 + w.recent) - ln(1 + w.previous) AS value,
       w.recent + w.previous AS n
FROM p JOIN windowed AS w USING (product_id)
WHERE w.previous >= $min_previous
