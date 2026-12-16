# Kaizen: Architecture (Design Doc)

> **Status:** v0 skeleton (Phase 0). Diagrams are added in Phase 1 under `docs/diagrams/`.
> Decisions referenced as ADR-xxx live in `docs/ADR.md`; invariants as INV-xx in `docs/SPEC.yaml`.

## 1. System overview

Five layers, left to right. Every number a user sees is computed by deterministic code;
the LLM only routes, retrieves and explains.

```
Sources ─► 1 Ingestion ─► 2 Medallion (Bronze ► Silver ► Gate ► Gold)
       ─► 3 Semantic layer + ML models ─► 4 Agentic analytics ─► 5 App (Streamlit/API)
                              └──────── MLOps & LLMOps across all layers ────────┘
```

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
