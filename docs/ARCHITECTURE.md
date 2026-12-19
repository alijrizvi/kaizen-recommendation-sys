# Kaizen: Architecture (Design Doc)

> **Status:** v1 (Phase 1). Diagram sources live in `docs/diagrams/` (Mermaid; GitHub renders them inline).
> Decisions referenced as ADR-xxx live in `docs/adr/`; invariants as INV-xx in `docs/SPEC.yaml`.

## 1. System overview

Five layers, left to right. Every number a user sees is computed by deterministic code;
the LLM only routes, retrieves and explains.

```mermaid
flowchart LR
  subgraph SRC["Sources"]
    A1["Amazon Reviews '23<br/>(Electronics, static)"]
    A2["Best Buy API<br/>(live prices, temp cache)"]
  end
  subgraph ING["1 · Ingestion"]
    B1["Scheduled polling<br/>GitHub Actions cron"]
    B2{"Data quality gate"}
  end
  subgraph MED["2 · Medallion (DuckDB + Parquet)"]
    C1["Bronze<br/>data/01_raw<br/>raw JSON, immutable"]
    C2["Silver<br/>data/02_interim<br/>typed, deduped, conformed"]
    C3{"Anomaly gate<br/>scam / suspicious reviews"}
    C4["Gold<br/>data/03_processed<br/>star schema"]
  end
  subgraph SEM["3 · Semantic + ML"]
    D1["semantic/metrics.yml<br/>governed KPIs"]
    D2["Models: recommender ·<br/>anomaly · elasticity · causal"]
    D3["Vector index<br/>(review + product text)"]
  end
  subgraph AGT["4 · Agentic analytics"]
    E1["Scope gate + router"]
    E2["Read-only MCP tools"]
    E3{"Receipt Auditor +<br/>groundedness check"}
  end
  subgraph APP["5 · App"]
    F1["Streamlit app +<br/>FastAPI"]
    F2["Notebooks"]
  end
  A1 --> B1
  A2 -. live lookups .-> E2
  B1 --> B2 -->|pass| C1 --> C2 --> C3 -->|clean| C4
  C3 -->|flagged| Q["Quarantine"]
  C2 -->|chunk + embed| D3
  C4 --> D1 --> E2
  C4 --> D2 --> E2
  D3 --> E2
  E1 --> E2 --> E3 --> F1
  D1 --> F2
  C4 -. optional publish .-> CL["Azure SQL / Fabric<br/>(ADR-004)"]
```

_Source: `docs/diagrams/01_system_overview.mmd`_

## 2. Data architecture

The **data architecture** is the whole path from source to Gold (ingestion pattern,
storage layers, transformations, quality gates). The **data model** is one part of it:
the Gold star schema.

| Layer | Folder (ADR-006) | What happens | Notes |
|---|---|---|---|
| Ingestion | n/a | **Polling** on a schedule (GitHub Actions cron) | Retail APIs rarely offer webhooks to third parties, so polling is the default. Idempotent by run_id + content hash. |
| **Bronze** | `data/01_raw` | Raw API payloads (JSON) + audit columns | Immutable; never edited. Respect source caching terms (ADR-003). |
| **Silver** | `data/02_interim` | Typed, deduplicated, standardized names (e.g., `product_name`), conformed ids | Transforms as version-controlled **SQL models** (DuckDB), not database stored procedures: testable, diffable, portable. |
| **Anomaly gate** | between Silver and Gold | Flags suspicious listings/reviews (rules + Isolation Forest) | Flagged rows are quarantined; INV-03. |
| **Gold** | `data/03_processed` | Star schema (facts + dimensions), point-in-time features | Grain written on every fact. 1:* joins only. |

**Gold star schema (draft, finalized in Phase 2):**
`fact_price_snapshot` (product × day) · `fact_review` (one row per review) ·
`fact_anomaly_flag` · `fact_recommendation_served` · `dim_product` · `dim_user`
(hashed) · `dim_date`.

```mermaid
erDiagram
  DIM_PRODUCT ||--o{ FACT_PRICE_SNAPSHOT : "priced in"
  DIM_DATE ||--o{ FACT_PRICE_SNAPSHOT : "on"
  DIM_PRODUCT ||--o{ FACT_REVIEW : "reviewed in"
  DIM_USER ||--o{ FACT_REVIEW : "writes"
  DIM_DATE ||--o{ FACT_REVIEW : "on"
  DIM_PRODUCT ||--o{ FACT_ANOMALY_FLAG : "flagged in"
  DIM_PRODUCT ||--o{ FACT_RECOMMENDATION_SERVED : "shown in"
  DIM_USER ||--o{ FACT_RECOMMENDATION_SERVED : "sees"
  DIM_PRODUCT {
    string product_id PK
    string product_name "standardized in Silver"
    string brand
    string category
    string price_tier
  }
  DIM_USER {
    string user_id PK "hashed, no PII"
    string segment
  }
  DIM_DATE {
    int date_id PK
    date snapshot_date
    string iso_week
    bool is_sale_event
  }
  FACT_PRICE_SNAPSHOT {
    string product_id FK
    int date_id FK
    float price "grain: product x day"
    float regular_price
    timestamp as_of "00:01 local, INV-04"
  }
  FACT_REVIEW {
    string review_id PK "grain: one review"
    string product_id FK
    string user_id FK
    int date_id FK
    int rating
    bool is_clean "from anomaly gate"
  }
  FACT_ANOMALY_FLAG {
    string product_id FK
    string reason
    float score
  }
  FACT_RECOMMENDATION_SERVED {
    string user_id FK
    string product_id FK
    int rank_position
    string decision "Buy / Wait / Skip"
    string model_version
  }
```

_Source: `docs/diagrams/03_gold_star_schema.mmd`_

**Consumption:** notebooks in `notebooks/` and the app read Gold **through the semantic
layer**, not raw tables. A BI tool is optional.

## 3. Semantic layer

`semantic/metrics.yml` defines entities, dimensions, measures and metrics once. Notebooks,
the app, eval tests and the AI agent all use these definitions, so "discount" or "demand"
means the same thing everywhere. `docs/GLOSSARY.md` is the human-readable view.

## 4. ML & decision layer

- **Recommender:** cold-start questionnaire (content/knowledge-based) → popularity
  baseline → collaborative filtering → hybrid. Evaluated with NDCG@5 vs baseline.
- **Anomaly detection:** scam / suspicious listing alerts; evaluated on injected
  synthetic attacks.
- **Demand elasticity:** price vs demand proxy by category and season (method depends on
  ADR-003).
- **Causal inference:** effect of discounts and sale events on demand (product level).
- **Decision policy:** Buy / Wait / Skip, filtered by SPEC invariants and guardrails.

## 5. Agentic analytics architecture

**Agentic analytics = deploying AI properly on a governed data foundation:** governed
data + semantic layer + typed tools + guardrails + evals + observability. Most of the
"intelligence" lives in the data and semantic layers; the agent part stays small (ADR-002).

```mermaid
flowchart TD
  Q["User question"] --> PII["Mask PII<br/>(INV-05)"]
  PII --> SG{"Scope gate<br/>in scope? specific?"}
  SG -->|vague| CL["Ask one clarifying question"]
  SG -->|out of scope| DEC["Decline with reason"]
  SG -->|ok| R{"Router<br/>(small model)"}
  R -->|numbers| SQL["Semantic SQL tools<br/>query_metric · get_recommendations"]
  R -->|text| RAG["RAG: hybrid search + rerank<br/>over review/product text"]
  R -->|both| SQL & RAG
  SQL --> REC["JSON receipts"]
  RAG --> EV["Evidence chunks"]
  REC --> C["Composer<br/>(stronger model, no math)"]
  EV --> C
  C --> AUD{"Receipt Auditor +<br/>groundedness check"}
  AUD -->|pass| OUT["Answer + receipts + citations"]
  AUD -->|fail ≤2x| C
  AUD -->|still failing| BLK["Block + show data only"]
```

_Source: `docs/diagrams/04_agent_request_flow.mmd`_

See ADR-008 for why numbers and text take separate paths.

**Request path:**
1. **Scope gate + router** (small, cheap model): masks PII, checks scope and specificity,
   picks an intent: `recommend` · `deal_check` · `compare` · `explain` · `scam_check`.
2. **Tools via MCP** (read-only): `query_metric`, `get_recommendations`,
   `check_listing`, `search_products` (RAG).
3. **RAG pipeline:** chunk product text → embed → hybrid search (keyword + vector) →
   rerank → pass top chunks as evidence.
4. **Composer** (stronger model): writes the answer from receipts and evidence only.
5. **Guardrails:** Receipt Auditor (numbers), groundedness check (RAG claims), PII scan
   (`config/guardrails.yaml`).
6. **Observability:** traces per step (latency, tokens, cost, versions) and the golden
   eval set in CI.

## 6. Sample data flow (one product, end to end)

```mermaid
sequenceDiagram
  autonumber
  participant Cron as Weekly cron
  participant Src as Source data
  participant Br as Bronze
  participant Si as Silver
  participant Gate as Anomaly gate
  participant Go as Gold
  participant Sem as Semantic layer
  participant User as Student
  participant Agent as Copilot
  Cron->>Src: Poll new product + review data
  Src-->>Br: Raw JSON + run_id + hash (idempotent)
  Br->>Si: Standardize names, dedupe retries, type columns
  Si->>Gate: Score listing + reviews (rules + Isolation Forest)
  Gate->>Go: Clean rows into fact and dimension tables
  Go->>Sem: discount_pct, price_vs_30d_low, review_velocity
  User->>Agent: "Good notepad for lecture notes under $300?"
  Agent->>Sem: query_metric + get_recommendations (read-only)
  Sem-->>Agent: JSON receipts (values, definitions, as-of time)
  Agent-->>User: "Buy now: 18% below its 30-day average" (auditor-verified)
```

_Source: `docs/diagrams/02_data_flow.mmd`_

1. The weekly poll fetches a digital notepad's listing and price → Bronze.
2. Silver standardizes the name and dedupes retries.
3. The anomaly gate sees a normal price and review pattern → passes to Gold.
4. Gold records today's price snapshot; the price is 18% below its 30-day average.
5. The semantic layer computes `discount_pct` and `price_vs_30d_low`.
6. A student asks: *"Good notepad for lecture notes under $300?"*
7. The router picks `recommend`; tools return ranked products + receipts.
8. The auditor verifies the numbers → **"Buy now: 18% below its 30-day average."**

## 7. MLOps & LLMOps (Phase 5)

CI on every PR (ruff, pytest, evals on a mocked LLM) · weekly scheduled refresh · model
registry with a promotion gate (INV-02) · Docker · drift, freshness and spend alerts.

## 8. Architect's lens (filled in Phase 6)

Trade-offs, scale story ("what changes at 100×"), cost model, data contracts and the
governance/security model.
