# Data Engineering Standards

> Rules every pipeline in Kaizen follows. Coding agents treat these as requirements;
> each rule marked **[test]** must have an automated check in `tests/`.
> Owner: Ali Rizvi · Status: v1 (2026-12-19)

Two pipelines share these standards:
1. **Medallion lakehouse** (structured data): Bronze → Silver → anomaly gate → Gold.
2. **RAG ingestion** (text data): Silver text → chunks → embeddings → vector index (ADR-010).

---

## 1. Bronze (`data/01_raw`)

- **Immutable.** Append-only; never edited or deleted (ADR-006).
- **Raw first.** Save the source payload exactly as received, before any parsing.
- **Audit columns on every row:** `run_id`, `ingested_at` (UTC), `source`, `content_hash`.
- **Idempotent loads.** Re-running the same replay week inserts **0** new rows
  (dedupe on `source_id` + `content_hash`). **[test]**
- **Replay feed (ADR-009):** each run loads the next real week(s) by timestamp and records
  its watermark.

## 2. Silver (`data/02_interim`)

Silver turns raw data into typed, clean, conformed tables. Transforms are
version-controlled **SQL files** run on DuckDB (not database stored procedures).

### 2.1 Duplicates (mandatory)
- **Detect** (data-quality check, must return 0 rows) **[test]**:
  ```sql
  SELECT review_id, COUNT(*) AS n
  FROM silver.reviews
  GROUP BY review_id
  HAVING COUNT(*) > 1;
  ```
- **Remove** (transform: keep the latest version of each key):
  ```sql
  SELECT *
  FROM bronze.reviews
  QUALIFY ROW_NUMBER() OVER (PARTITION BY review_id ORDER BY ingested_at DESC) = 1;
  ```

### 2.2 Text, keys and categories
- **Trim** leading/trailing whitespace on every string so joins and `GROUP BY` keys don't
  split silently. **[test]**
- **Allowed special characters** in **keys, codes and category values**: `_ - / ' & * +`.
  Product names also keep `. , ( ) :` (e.g., "iPad Pro 11-inch (M4)"). Free text
  (reviews, descriptions) keeps full punctuation for RAG.
- **One taxonomy.** Collapse synonyms and variants into agreed labels via a mapping table
  (e.g., "Earbuds", "In-Ear Headphones" → `Headphones & Audio`). Missing values become
  `'UNKNOWN'` (or `'n/a'` where "not applicable" is the true meaning).
- **Casing.** Standardize casing on enum-like columns; raw values stay in Bronze for audit.

### 2.3 Numbers and currency
- **Money is `DECIMAL(12,2)`, never `FLOAT`** (floats introduce rounding errors).
- **Explicit casts everywhere.** Never rely on implicit casting. Guard against integer
  division: cast an operand to `DECIMAL`/`DOUBLE` (or multiply by `1.0`) before dividing.
- **Parse price strings** such as `"$1,249.99"`, `"None"` or ranges into one decimal
  column plus a `price_parse_status`; normalize European separators (`1.249,99`) if seen.
- **Strip trailing `.0`** from stringified IDs before integer casts.
- **Recompute derived amounts** (e.g., `price * (1 - discount)`) after casting inputs;
  never trust source-computed totals.

### 2.4 Dates and timestamps
- Parse raw strings/epochs into `DATE` / `TIMESTAMP` (UTC).
- Derive helper fields when useful: `iso_week`, `month`, `day_of_week`, `is_sale_event`.

### 2.5 Nulls, rules and quality flags
- **Critical non-nulls** (keys and core measures, e.g., `review_id`, `product_id`,
  `rating`, `review_ts`): rows missing them go to `silver.quarantine`. **[test]**
- **Optional attributes** stay nullable; don't invent fill values.
- **Domain rules:** flag or filter negative prices, ratings outside 1–5, test records and
  extreme statistical spikes.
- **Quality columns:** every Silver table has `is_valid` and `dq_reason`; invalid rows are
  routed to `silver.quarantine`, never silently dropped.
- **Privacy:** user IDs are hashed again in Silver; no raw PII leaves Bronze (INV-05).
- **Synthetic isolation:** `is_synthetic` is carried on every row (INV-08).

## 3. Anomaly gate (between Silver and Gold)

Row-level check for suspicious listings and reviews (rules + Isolation Forest). Flagged
rows go to `fact_anomaly_flag` and are excluded from Gold facts used for training and
recommendations (INV-03). See ADR-011 for how this gate differs from the drift check and
the model promotion gate.

How it runs (slice 3.4, `kaizen.anomaly`):

| Detector | Catches | Notes |
|---|---|---|
| Rule: review burst | ≥ N reviews in one day, mostly unverified | Explainable, in `gold.sql` |
| Rule: low price | Price < 25% of the category median | Explainable, in `gold.sql` |
| Isolation Forest | Unusual *combinations*: volume, unverified share, 5-star share, rating spread, one-time reviewers, burstiness, price ratio | Learns "normal" from real rows only; products with < 10 reviews are not scored |

- **Validation:** `scripts/evaluate_anomaly.py` injects three attack types with known labels
  (bursts, scam prices, slow 5-star drips) and checks recall and false-positive rate against
  SPEC INV-12.
- **Statistics:** a chi-squared test of independence (verified status × high-volume day)
  reports Cramér's V and n, and is suppressed when expected counts are too small (INV-11).

## 4. Gold (`data/03_processed`)

- **Star schema** (`docs/diagrams/03_gold_star_schema.mmd`): facts surrounded by
  dimensions; surrogate keys; **grain written on every fact**.
- **1:\* joins only.** No many-to-many joins exposed to the semantic layer.
- **Measures** are sums/counts over facts; **metrics** (including ratios such as
  `discount_pct`) are defined once in `semantic/metrics.yml`.
- **Point-in-time features** only: no future leakage (INV-06).

## 5. RAG ingestion

- **Source:** cleaned Silver text only (never raw Bronze), catalog products only (joined to
  `dim_product`, so the category guard applies to text too).
- **Scope:** the 30 most helpful reviews per product (newest breaks ties), ~84k chunks max;
  `config/rag.yaml`. Embedding all 2.47M reviews would take hours on 2 CPU cores for little gain.
- **Chunking:** one review per chunk when short; long reviews split on word boundaries at
  ~300 tokens (1,200 chars) with ~50 tokens overlap. Every chunk carries metadata:
  `chunk_id`, `review_id`, `product_id`, `category`, `review_date`, `rating`, `verified`,
  `helpful_vote`, `is_synthetic`. No user ids.
- **Privacy:** PII is masked before indexing with the same rule the agent uses (INV-05).
- **Embeddings + index + reranking:** per ADR-010. **Build once, reuse:** the index stores a
  content fingerprint (chunk ids + text + model); a cached index is reused only if it
  matches, otherwise rebuilt. Builds log progress per batch and stop after the first batch
  if the measured speed can't finish within the time budget. The lake persists in Azure
  since Phase 5.2 (`kaizen.cloud`): the index is pulled before a run and pushed after a successful one;
  only changed files move (content hashes in `_sync.json`).
- **Filters:** synthetic chunks are never indexed and are filtered again at query time (INV-08).
- **Checks every run:** known-answer self-retrieval hit rate@5 on 200 chunks, timings and
  throughput in `reports/review_index.json`.

## 6. Every pipeline run

- Data-quality gate fails loudly: the run stops, alerts, and the last good Gold stays live.
- Each run logs `run_id`, row counts per layer, quarantine counts and duration.

## Reliability practices (scale, drift, noise)

Learned from the first real runs on 2.5M Amazon reviews.

**Scale**
- Fixtures prove logic; only volume proves scale. Before merging model or evaluation code,
  benchmark it on synthetic data at **10x the real size** and record time and peak memory.
- Never build an (all users x all items) matrix. Score only the users being served, in
  batches; mask already-seen items before taking the top-k; process big jobs in user chunks.
- Every workflow step has a timeout, so a hang fails in minutes, not hours.

**Drift (SPEC INV-13, ADR-011 batch gate)**
- Each run compares the latest 4 weeks with the prior year: PSI per feature (rating,
  verified share, helpful votes, price mix, category mix) plus a review-volume ratio.
- PSI < 0.10 stable, 0.10-0.25 watch, > 0.25 alert. Alerts appear as warnings on the run
  and mark it for review; they never stop training.
- The volume check needs only a solid baseline: a collapsing latest window *is* the signal.

**Noise**
- Statistical results always carry effect sizes and n; too-small expected counts are
  suppressed (INV-11).
- A surge needs a minimum number of reviews before it is labelled (INV-09).
- Calibration needs both small ECE and a predicted/actual ratio near 1 (INV-10): with rare
  events, absolute error looks tiny even when the model is 2x off.
- Check data coverage before trusting a "significant" change (the 2023 fade).

## Category guard (taxonomy leaks)

Found on real data (slice 4.2): Kindle novels sat inside *Tablets & E-readers* because the
category level "Kindle Store" contains the keyword "kindle".

- **Exclusions match whole category levels, never substrings** (`EXCLUDED_LEVELS` in
  `pipeline/_config.py`): "Books" must not remove "Chromebooks" or notebook computers.
- **Second guard on Amazon's `main_category`** (`EXCLUDED_MAIN_CATEGORIES`) at catalog selection.
- **Every run audits what landed in each category** (`scripts/category_audit.py`: top paths,
  main categories, excluded listings found); a leak becomes a warning on the run.

