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
    F1["React web app +<br/>FastAPI"]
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
- **Decision policy** (`kaizen.decision`, SPEC INV-17): Strong Buy / Buy / Wait / Skip plus a
  reason, from fixed rules over the semantic layer. Advice only; the shopper decides.

## 5. Agentic analytics architecture (as built, Phase 4)

**Agentic analytics = deploying AI properly on a governed data foundation:** governed
data + semantic layer + typed tools + guardrails + evals + observability. Most of the
"intelligence" lives in the data and semantic layers; the agent part stays small (ADR-002,
ADR-013). **The AI chooses and explains; tested code computes and checks.**

```mermaid
flowchart TD
  Q["User question"] --> PII["Mask PII (INV-05)"]
  PII --> R{"Router (small model)<br/>strict tool menu, max 6 calls<br/>out of scope → no tools"}
  R -->|numbers| SQL["query_metric · find_products<br/>anomaly_status · recommend"]
  R -->|what reviewers say| RAG["search_reviews<br/>LanceDB hybrid + reranker"]
  SQL --> REC["Rows + receipts<br/>(formula, filters, as_of, digest)"]
  RAG --> EV["Review chunks + chunk_ids"]
  REC --> C["Composer (mid model)<br/>writes from evidence only, no math<br/>scope rules: decline + redirect"]
  EV --> C
  C --> AUD{"Receipt Auditor (hard)<br/>+ citation check (soft)"}
  AUD -->|pass| OUT["Answer + receipts + [r:id] citations"]
  AUD -->|fail, retry ≤ 2 with feedback| C
  AUD -->|numbers still wrong| BLK["Block: show verified rows only"]
  AUD -->|citations still wrong| CAV["Answer + caveat"]
  OUT --> TR["Trace (time, tokens, cost, verdicts)<br/>+ 👍/👎 feedback"]
```

_Source: `docs/diagrams/04_agent_request_flow.mmd`_

See ADR-008 for why numbers and text take separate paths.

**Request path:**
1. **PII masking** (`kaizen._pii`): emails, phones, cards, SSNs masked before any text leaves
   for a model provider; the same rule masks review text before indexing.
2. **Router** (`gpt-6-luna` by default; provider is config, ADR-005): picks tools from a strict
   menu (schemas from Pydantic models, metric names as an enum); out-of-scope questions call no
   tools. User identity comes from the session, never from the model.
3. **Read-only tools** (`kaizen.tools`, also served over MCP): `list_metrics`, `query_metric`,
   `find_products`, `anomaly_status`, `recommend`, `search_reviews`. Numbers come only from the
   semantic layer; each result carries a receipt. SQL stays in receipts and never goes to a model.
4. **RAG** (`kaizen.rag`, ADR-010): 30 most helpful reviews per product → chunks → bge-small
   vectors + keyword index in LanceDB → hybrid search, prefiltered → bge-reranker on the top 20.
   Built once and reused via a content fingerprint.
5. **Composer** (`gpt-6.1-terra`): 2-5 sentences from the evidence only; quotes reviews as
   opinion with `[r:<chunk_id>]` citations; declines off-topic asks in one sentence.
6. **Guardrails** (`config/guardrails.yaml`): Receipt Auditor checks every number at the
   precision written (hard: retry, then block); citation check (soft: retry, then caveat).
7. **Observability** (4.7): a trace per answer (spans with time, tokens, result; cost; verdicts)
   in local JSONL; 👍/👎 attach by `trace_id`; 👎 answers become draft golden cases.
8. **Evals** (INV-16): 30 golden questions recorded once with the real models and replayed free
   in CI; bars: numeric grounding 100%, tool choice / citations / scope ≥ 90%. Recording #2:
   100 / 96 / 100 / 100%.

**What we chose not to build (yet), and why:** a separate scope-gate model (the scope rules in
the prompts reached 10/10 on the evals), specialist subagents (no eval shows a need), an LLM
judge for review faithfulness (needs ~50 human labels first), a hosted tracer (local JSONL
covers it at $0).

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

> **Target flow.** Price snapshots (`discount_pct`, `price_vs_30d_low`) need the price-history
> add-on; until then the copilot answers with ratings, momentum, launches, verified share,
> anomaly status, recommendations and review evidence, and says "coming soon" for price changes.

1. The weekly poll fetches a digital notepad's listing and price → Bronze.
2. Silver standardizes the name and dedupes retries.
3. The anomaly gate sees a normal price and review pattern → passes to Gold.
4. Gold records today's price snapshot; the price is 18% below its 30-day average.
5. The semantic layer computes `discount_pct` and `price_vs_30d_low`.
6. A student asks: *"Good notepad for lecture notes under $300?"*
7. The router picks `recommend`; tools return ranked products + receipts.
8. The auditor verifies the numbers → **"Buy now: 18% below its 30-day average."**

## 7. MLOps on Azure (as built, Phase 5)

**Decided in ADR-014, built in slices 5.1-5.7 (2026-12-28/29).** Everything below is Bicep in
`infra/main.bicep`, deployed by GitHub Actions with OIDC. No key exists in code, logs or Azure.

```
 GitHub (merge to main)                         Azure: resource group rg-kaizen (South Central US)
 ├─ CI: ruff, pytest, golden evals, Bicep lint
 ├─ infra.yml ── OIDC (id-kaizen-github) ──────▶ Bicep what-if → deploy
 ├─ image.yml ── build + smoke ── AcrPush ─────▶ ACR acrkaizen…  (image tagged with the commit SHA)
 └─ pipeline.yml (full research run) ──────────▶ ADLS Gen2 lake  bronze / silver / gold
                                                   gold/registry (champion) · gold/quarantine (held)
 Sunday 3 AM Chicago:
   Container Apps Job job-kaizen-weekly (4 vCPU / 8 GiB, 90-min cap, no retries)
   identity id-kaizen-job: AcrPull (image) · Blob Data Contributor (lake) · KV Secrets User (vault)
   lean refresh → promotion gate (INV-02) → push lake → crown champion last
   logs → diagnostic setting → Log Analytics (30 days, 0.1 GB/day cap)
   failed or held → metric alert → action group → owner's email (docs/RUNBOOK.md)
```

| Piece | Azure service | Key choice |
|---|---|---|
| Lake | ADLS Gen2 (Standard LRS) | Shared keys off, no public access, 7-day soft delete; sync only changed files (content hashes) |
| Images | Container Registry Basic | No admin user; push = AcrPush (GitHub), pull = AcrPull (job) |
| Compute | Container Apps Job, workload-profiles Consumption | Scale to zero; pay per second inside the free grant |
| Identity | 2 user-assigned managed identities | GitHub deploys via a federated credential; the deployer may grant only 4 named data roles (ABAC condition) |
| Secrets | Key Vault (RBAC mode) | Empty on purpose: the pipeline never calls an LLM; the OpenAI key arrives with the Phase 6 API |
| Model governance | `gold/registry` + `gold/quarantine` | NDCG@5 or precision@5 dropping >10% holds the champion and freezes the week's lake |
| Monitoring | Log Analytics + one metric alert | Keyless log routing; one monitored series; email only |
| Cost guard | Budget "smoke_detector" ($1, alerts at 1%) | Fired at $0.02 on day 5 (the registry), as designed |

**Two security planes.** *Admin plane:* only the owner (Cloud Shell, bootstrap once) and the
GitHub workflow identity (scoped to one resource group, acting only on merged code). *Data plane:*
only the job's managed identity and the deployer's narrow data roles. No AI coding agent holds
Azure credentials.

**Owner's done checks (status 2026-12-29):** (1) no secrets: gitleaks over the whole history finds
none (one documented false positive: a public Azure role id); GitHub secret scanning + push
protection on. (2) A run writes Gold to ADLS and the next one reuses it: verified on the 2026-12-29 pipeline
run (review index pulled from Azure, 20 files, reused as-is, 0 bytes re-uploaded); the weekly job
succeeded on a manual run; its first scheduled run is Sunday 2027-01-03. (3) $0 billed: $0.02 of credit used by day 5, about $4 expected by teardown.

**Lessons the cloud taught (each is now a test):** OIDC subjects use ids, not names · the
deploy identity needs AcrPush, not Contributor · a 5-minute OIDC token outlives no long wait ·
every provider a template uses must be registered · `az … | tee` hides failures without
pipefail · the az CLI misreads dash-arguments.

**What we chose not to build (and why):** private endpoints (no VNet needed for one weekly job;
cost) · Azure SQL / Fabric semantic model (the semantic layer stays in code, one definition) ·
ACR Tasks (may be paused on free credit) · Application Insights (no web app yet; Phase 6) ·
zone-redundant storage (a rebuildable lake; LRS is enough).

**After the trial:** the teardown workflow deletes `rg-kaizen`; removing the `AZURE_CLIENT_ID`
variable turns every Azure step off, and the project keeps running on GitHub and locally.

## 8. Web app (as built, Phase 6)

```
Browser: React (web/)  ── /api ──▶  FastAPI (kaizen.api)
  Picks · Product · Ask               ├─ tools.recommend ─────────▶ Gold (batch picks)
  types generated from                ├─ kaizen.decision (INV-17) ▶ semantic layer
  contracts/openapi.json              ├─ kaizen.product ──────────▶ semantic layer + anomaly flags
                                      └─ kaizen.agent.ask ────────▶ section 5, within INV-18 spend caps
```

- **The UI displays, the API decides.** No number or rule is computed in the browser.
- **One contract.** Pydantic models → `contracts/openapi.json` → `web/src/api/types.ts`; CI fails if
  either step is stale, so the two halves can't drift apart.
- **Identity:** demo aliases only; hashed ids never reach the browser.
- **Ask:** free questions spend the owner's credits within $0.10 per visitor and $0.40 per day; then
  the visitor's own key pays. That key lives in the tab's memory and one request, nowhere else.
- **Tests:** unit tests on both sides, plus a real browser on `kaizen.demo` (made-up data, scripted
  models) with accessibility checks in light and dark at phone width.
- **Hosting:** ADR-016. A server-free demo is published on GitHub Pages; the full app is decided, not launched.

## 9. Architect's lens

| Question | Answer today | What changes at 100x |
|---|---|---|
| Read path | DuckDB scans Parquet per request: about 0.15-0.2 s with 1.5M made-up reviews | Precompute labels and product pages in the weekly batch; serve rows by key |
| Write path | Weekly batch; the only live write is the spend ledger | Same batch on partitioned data; ledger in a managed database |
| Model serving | Batch scores, no live inference | Keep batch; add online features only if an experiment shows a lift |
| AI cost | Mean $0.005 per question, capped by INV-18 | Cache common questions; per-account limits with real sign-in |
| Main trade-off | Simple and nearly free, but picks are as old as the last batch | Fresher data costs money and operations |

**Known limits:** reviews stand in for purchases · no price history, so "Wait" never predicts a drop ·
label cutoffs are hypotheses · affordability (INV-01) waits for a savings input · the free allowance
follows a browser session, so the daily cap is the real limit.
