-- Rating shrunk towards the category mean: (C * m + sum) / (C + n).
-- The category mean is computed over ALL unflagged products in the category (window
-- function) before filters apply, so a filter never changes the prior.
WITH per_product AS (
    SELECT p.product_id, p.category, count(*) AS n, sum(r.rating) AS rating_sum
    FROM gold.dim_product AS p
    JOIN gold.fact_review AS r USING (product_id)
    WHERE NOT p.is_flagged AND r.is_clean AND NOT r.is_synthetic AND r.review_ts < $as_of
    GROUP BY ALL
),
with_prior AS (
    SELECT *,
           sum(rating_sum) OVER (PARTITION BY category) / sum(n) OVER (PARTITION BY category) AS category_mean
    FROM per_product
)
SELECT p.product_id, p.product_name, p.category, p.brand, CAST(p.price AS DOUBLE) AS price,
       ($prior_weight * w.category_mean + w.rating_sum) / ($prior_weight + w.n) AS value,
       w.n
FROM gold.dim_product AS p
JOIN with_prior AS w USING (product_id)
WHERE TRUE /*FILTER*/
