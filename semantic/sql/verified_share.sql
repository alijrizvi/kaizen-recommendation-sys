-- Share of real reviews from verified purchases (cleaned reviews kept: the share is the signal).
WITH p AS (
    SELECT * FROM gold.dim_product AS p
    WHERE NOT p.is_flagged /*FILTER*/
)
SELECT p.product_id, p.product_name, p.category, p.brand, CAST(p.price AS DOUBLE) AS price,
       avg(CASE WHEN r.verified THEN 1.0 ELSE 0.0 END) AS value,
       count(*) AS n
FROM p
JOIN gold.fact_review AS r USING (product_id)
WHERE NOT r.is_synthetic AND r.review_ts < $as_of
GROUP BY ALL
