-- Average rating in the last 90 days minus the average before (needs >= 10 earlier reviews).
WITH p AS (
    SELECT * FROM gold.dim_product AS p
    WHERE NOT p.is_flagged /*FILTER*/
),
split AS (
    SELECT r.product_id,
           avg(r.rating) FILTER (WHERE r.review_ts >= date_add($as_of, INTERVAL '-90 days')) AS recent_avg,
           avg(r.rating) FILTER (WHERE r.review_ts <  date_add($as_of, INTERVAL '-90 days')) AS earlier_avg,
           count(*)      FILTER (WHERE r.review_ts >= date_add($as_of, INTERVAL '-90 days')) AS recent_n,
           count(*)      FILTER (WHERE r.review_ts <  date_add($as_of, INTERVAL '-90 days')) AS earlier_n
    FROM gold.fact_review AS r
    JOIN p USING (product_id)
    WHERE r.is_clean AND NOT r.is_synthetic AND r.review_ts < $as_of
    GROUP BY r.product_id
)
SELECT p.product_id, p.product_name, p.category, p.brand, CAST(p.price AS DOUBLE) AS price,
       s.recent_avg - s.earlier_avg AS value,
       s.recent_n AS n
FROM p JOIN split AS s USING (product_id)
WHERE s.earlier_n >= 10
