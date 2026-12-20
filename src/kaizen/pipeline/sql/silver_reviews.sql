-- Silver reviews: typed, trimmed, hashed users (INV-05), deduplicated, invalid rows quarantined.
-- Rules: docs/DATA_ENGINEERING_STANDARDS.md §2.
CREATE OR REPLACE TEMP TABLE _parsed_reviews AS
SELECT
    json_extract_string(raw_json, '$.user_id')                                        AS user_raw,
    trim(json_extract_string(raw_json, '$.parent_asin'))                              AS product_id,
    TRY_CAST(json_extract_string(raw_json, '$.timestamp') AS BIGINT)                  AS ts_ms,
    TRY_CAST(json_extract_string(raw_json, '$.rating') AS DOUBLE)                     AS rating,
    trim(json_extract_string(raw_json, '$.title'))                                    AS review_title,
    trim(json_extract_string(raw_json, '$.text'))                                     AS review_text,
    coalesce(TRY_CAST(json_extract_string(raw_json, '$.verified_purchase') AS BOOLEAN), false) AS verified,
    coalesce(TRY_CAST(json_extract_string(raw_json, '$.helpful_vote') AS INTEGER), 0) AS helpful_vote,
    coalesce(TRY_CAST(json_extract_string(raw_json, '$.is_synthetic') AS BOOLEAN), false) AS is_synthetic,
    ingested_at,
    line_no
FROM read_parquet('__BRONZE__/reviews/*.parquet');

CREATE OR REPLACE TEMP TABLE _keyed_reviews AS
SELECT
    sha256(user_raw || '|' || product_id || '|' || CAST(ts_ms AS VARCHAR)) AS review_id,
    sha256(user_raw)                                                       AS user_id,
    product_id,
    epoch_ms(ts_ms)                                                        AS review_ts,
    rating,
    review_title,
    review_text,
    verified,
    helpful_vote,
    is_synthetic,
    CASE
        WHEN user_raw IS NULL OR product_id IS NULL THEN 'missing_key'
        WHEN ts_ms IS NULL THEN 'missing_ts'
        WHEN rating IS NULL THEN 'missing_rating'
        WHEN rating NOT BETWEEN 1 AND 5 THEN 'rating_out_of_range'
    END                                                                    AS dq_reason,
    ingested_at,
    line_no
FROM _parsed_reviews;

-- Mandatory dedup: keep the latest version of each review key.
CREATE OR REPLACE TEMP TABLE _silver_reviews AS
SELECT * EXCLUDE (line_no)
FROM _keyed_reviews
QUALIFY row_number() OVER (PARTITION BY review_id ORDER BY ingested_at DESC, line_no DESC) = 1;

COPY (
    SELECT * EXCLUDE (dq_reason), true AS is_valid
    FROM _silver_reviews
    WHERE dq_reason IS NULL
) TO '__SILVER__/reviews.parquet' (FORMAT parquet);

COPY (
    SELECT 'reviews' AS source_table, review_id AS record_id, product_id, dq_reason, ingested_at
    FROM _silver_reviews WHERE dq_reason IS NOT NULL
    UNION ALL
    SELECT 'products', product_id, product_id, dq_reason, ingested_at
    FROM read_parquet('__SILVER__/products.parquet') WHERE NOT is_valid
) TO '__SILVER__/quarantine.parquet' (FORMAT parquet);
