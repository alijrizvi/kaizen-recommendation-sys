-- Flagged products / all products per category (flagged products are the point here).
SELECT p.category,
       avg(CASE WHEN p.is_flagged THEN 1.0 ELSE 0.0 END) AS value,
       count(*) AS n
FROM gold.dim_product AS p
WHERE p.category <> 'UNKNOWN' /*FILTER*/
GROUP BY p.category
