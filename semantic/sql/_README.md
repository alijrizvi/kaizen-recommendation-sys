# Metric SQL templates

One file per active metric in `semantic/metrics.yml`. The compiler (`src/kaizen/semantic`):
- creates read-only views `gold.dim_product` and `gold.fact_review` over the Gold Parquet files;
- replaces `/*FILTER*/` with `AND p.<column> <op> $f_<name>` for each validated filter
  (values are bound parameters, never pasted into the SQL);
- binds `$as_of` and the card's `params` (e.g. `$prior_weight`);
- wraps the template: `WHERE n >= min_n ORDER BY value LIMIT top_n`.

Contract: product-grain templates return `product_id, product_name, category, brand, price, value, n`;
category-grain templates return `category, value, n`. `p` is always the product alias.
