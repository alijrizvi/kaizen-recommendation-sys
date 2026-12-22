-- Exact mean star rating before the as-of date (never the rounded display).
WITH p AS (
    SELECT * FROM gold.dim_product AS p
    WHERE NOT p.is_flagged /*FILTER*/
)
SELECT p.product_id, p.product_name, p.category, p.brand, CAST(p.price AS DOUBLE) AS price,
       avg(r.rating) AS value,
       count(*) AS n
FROM p
JOIN gold.fact_review AS r USING (product_id)
WHERE r.is_clean AND NOT r.is_synthetic AND r.review_ts < $as_of
GROUP BY ALL
