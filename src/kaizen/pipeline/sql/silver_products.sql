-- Silver products: typed, trimmed, deduplicated, one Kaizen category, parsed prices.
-- Rules: docs/DATA_ENGINEERING_STANDARDS.md §2. Tokens like __BRONZE__ are filled in by Python.
CREATE OR REPLACE TEMP TABLE _parsed_products AS
SELECT
    trim(json_extract_string(raw_json, '$.parent_asin'))                              AS product_id,
    trim(regexp_replace(json_extract_string(raw_json, '$.title'), '\s+', ' ', 'g'))  AS product_name,
    coalesce(nullif(trim(json_extract_string(raw_json, '$.store')), ''), 'UNKNOWN')   AS brand,
    kaizen_category(CAST(json_extract(raw_json, '$.categories') AS VARCHAR))          AS category,
    json_extract_string(raw_json, '$.price')                                          AS price_raw,
    TRY_CAST(json_extract_string(raw_json, '$.average_rating') AS DECIMAL(3, 2))      AS average_rating,
    TRY_CAST(json_extract_string(raw_json, '$.rating_number') AS INTEGER)             AS rating_number,
    coalesce(TRY_CAST(json_extract_string(raw_json, '$.is_synthetic') AS BOOLEAN), false) AS is_synthetic,
    ingested_at,
    line_no
FROM read_parquet('__BRONZE__/products/*.parquet');

CREATE OR REPLACE TEMP TABLE _priced_products AS
SELECT
    *,
    CASE
        -- European format such as 1.249,99 -> 1249.99
        WHEN regexp_matches(trim(coalesce(price_raw, '')), '^\$?[0-9]{1,3}(\.[0-9]{3})+,[0-9]{2}$')
            THEN replace(replace(regexp_replace(price_raw, '[$\s]', '', 'g'), '.', ''), ',', '.')
        ELSE regexp_replace(coalesce(price_raw, ''), '[$,\s]', '', 'g')
    END AS price_clean
FROM _parsed_products;

CREATE OR REPLACE TEMP TABLE _silver_products AS
SELECT
    product_id,
    product_name,
    brand,
    category,
    price_raw,
    CASE
        WHEN price_raw IS NULL OR lower(trim(price_raw)) IN ('', 'none', 'null') THEN NULL
        WHEN regexp_matches(price_clean, '^[0-9]+(\.[0-9]+)?$')
            THEN TRY_CAST(price_clean AS DECIMAL(12, 2))
        WHEN regexp_matches(price_clean, '^[0-9]+(\.[0-9]+)?-[0-9]+(\.[0-9]+)?$')
            THEN TRY_CAST(split_part(price_clean, '-', 1) AS DECIMAL(12, 2))
    END AS price,
    CASE
        WHEN price_raw IS NULL OR lower(trim(price_raw)) IN ('', 'none', 'null') THEN 'missing'
        WHEN regexp_matches(price_clean, '^[0-9]+(\.[0-9]+)?$') THEN 'ok'
        WHEN regexp_matches(price_clean, '^[0-9]+(\.[0-9]+)?-[0-9]+(\.[0-9]+)?$') THEN 'range'
        ELSE 'unparseable'
    END AS price_status,
    average_rating,
    rating_number,
    product_id IS NOT NULL                                  AS is_valid,
    CASE WHEN product_id IS NULL THEN 'missing_key' END     AS dq_reason,
    is_synthetic,
    ingested_at
FROM _priced_products
QUALIFY row_number() OVER (PARTITION BY product_id ORDER BY ingested_at DESC, line_no DESC) = 1;

COPY (SELECT * FROM _silver_products) TO '__SILVER__/products.parquet' (FORMAT parquet);
