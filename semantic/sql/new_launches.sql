-- Products first reviewed within the 90 days before as_of, ranked by reviews so far.
WITH p AS (
    SELECT * FROM gold.dim_product AS p
    WHERE NOT p.is_flagged /*FILTER*/
),
life AS (
    SELECT r.product_id, min(r.review_ts) AS first_review, count(*) AS n
    FROM gold.fact_review AS r
    JOIN p USING (product_id)
    WHERE r.is_clean AND NOT r.is_synthetic AND r.review_ts < $as_of
    GROUP BY r.product_id
)
SELECT p.product_id, p.product_name, p.category, p.brand, CAST(p.price AS DOUBLE) AS price,
       CAST(l.n AS DOUBLE) AS value,
       l.n
FROM p JOIN life AS l USING (product_id)
WHERE l.first_review >= date_add($as_of, INTERVAL '-90 days')
