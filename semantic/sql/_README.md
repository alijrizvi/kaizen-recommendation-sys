# Metric SQL templates

One file per active metric in `semantic/metrics.yml`. The compiler (`src/kaizen/semantic`):
- creates read-only views `gold.dim_product` and `gold.fact_review` over the Gold Parquet files;
- replaces `/*FILTER*/` with `AND p.<column> <op> $f_<name>` for each validated filter
  (values are bound parameters, never pasted into the SQL);
- binds `$as_of` and the card's `params` (e.g. `$prior_weight`);
- wraps the template: `WHERE n >= min_n ORDER BY value LIMIT top_n`.

Contract: product-grain templates return `product_id, product_name, category, brand, price, value, n`;
category-grain templates return `category, value, n`. `p` is always the product alias.

## Writing conventions (performance and correctness)

1. **Keep predicates SARGable.** Put functions on the *parameter*, never on the column:
   `review_ts >= date_add($as_of, INTERVAL '-90 days')` lets DuckDB skip Parquet row groups
   using min/max statistics; `date_trunc('month', review_ts) = ...` forces a full scan.
   (DuckDB is columnar with no B-tree indexes by default, but zone-map pruning follows the same rule.)
2. **Filter before aggregating** (`WHERE`), **then filter aggregates** (`HAVING`, or the
   compiler's outer `WHERE n >= $min_n`).
3. **Rank or compute priors over the full population first, then apply caller filters**
   (see `price_percentile_in_category.sql`, `bayesian_rating.sql`), so a filter never changes
   what a number means.
4. **Ratios from sums, never averages of averages.**
5. **Dedup:** `HAVING count(*) > 1` *finds* duplicates; `QUALIFY row_number() OVER (...) = 1`
   *removes* them (used in Silver).
6. **DuckDB dialect:** `date_add(ts, INTERVAL '-90 days')` / `date_diff('day', a, b)`, not T-SQL
   `DATEADD` / `DATEDIFF`.
