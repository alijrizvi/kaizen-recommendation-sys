-- Reviews per week over the last 12 weeks (84 days).
WITH p AS (
    SELECT * FROM gold.dim_product AS p
    WHERE NOT p.is_flagged /*FILTER*/
)
SELECT p.product_id, p.product_name, p.category, p.brand, CAST(p.price AS DOUBLE) AS price,
       count(r.review_id) / 12.0 AS value,
       count(r.review_id) AS n
FROM p
JOIN gold.fact_review AS r USING (product_id)
WHERE r.is_clean AND NOT r.is_synthetic
  AND r.review_ts >= date_add($as_of, INTERVAL '-84 days')
  AND r.review_ts <  $as_of
GROUP BY ALL
