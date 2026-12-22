-- Percentile of price within the whole category (window function), THEN filters apply,
-- so "under $200" never shifts where a product sits among all its peers.
WITH ranked AS (
    SELECT p.*,
           percent_rank() OVER (PARTITION BY p.category ORDER BY p.price) * 100 AS pct,
           count(*)       OVER (PARTITION BY p.category) AS peers
    FROM gold.dim_product AS p
    WHERE NOT p.is_flagged AND p.price IS NOT NULL
)
SELECT p.product_id, p.product_name, p.category, p.brand, CAST(p.price AS DOUBLE) AS price,
       p.pct AS value,
       p.peers AS n
FROM ranked AS p
WHERE TRUE /*FILTER*/
