# Architecture Decision Records

One file per decision. Format: **Status · Context · Decision · Why · Trade-offs · Constraint** (what future agents must never violate). Statuses: `Proposed` → `Accepted` → `Superseded`.

| ADR | Title | Status |
|---|---|---|
| [ADR-001](ADR-001-target-audience-young-adults-and-early.md) | Target audience: young adults and early-career professionals | Accepted (age floor 18+ confirmed 2026-12-16) |
| [ADR-002](ADR-002-architecture-pattern-medallion-semantic-layer-single.md) | Architecture pattern: Medallion + Semantic Layer + single-agent harness | Accepted (amended) |
| [ADR-003](ADR-003-primary-data-source.md) | Primary data source | Accepted |
| [ADR-004](ADR-004-local-first-stack-microsoft-fabric-optional.md) | Local-first stack; Microsoft Fabric optional | Proposed |
| [ADR-005](ADR-005-llm-access-subscription-for-development-api.md) | LLM access: subscription for development, API for runtime | Accepted (2026-12-22) |
| [ADR-006](ADR-006-keep-the-vourakis-template-conventions.md) | Keep the Vourakis template conventions | Accepted |
| [ADR-007](ADR-007-spec-vs-guardrails-separate-files-one.md) | SPEC vs guardrails: separate files, one source of truth each | Accepted |
| [ADR-008](ADR-008-retrieval-vs-sql.md) | Retrieval vs SQL: deterministic SQL for numbers, vector RAG for text | Accepted (2026-12-19) |
| [ADR-009](ADR-009-data-feed-replay-and-synthetic-tests.md) | Data feed: real weekly replay + synthetic test scenarios | Accepted (2026-12-19) |
| [ADR-010](ADR-010-rag-stack.md) | RAG stack: LanceDB hybrid search + open-source embeddings and reranker | Accepted (2026-12-19) |
| [ADR-011](ADR-011-three-level-quality-gates.md) | Three quality gates at three levels: row, batch, model | Accepted (2026-12-19) |
| [ADR-012](ADR-012-model-lineup.md) | Model lineup: one job per model, common industry methods only | Accepted (2026-12-19) |
| [ADR-013](ADR-013-agent-router-composer-receipt-auditor.md) | Agent: one router + composer, checked by a deterministic Receipt Auditor | Accepted (2026-12-22) |
| [ADR-014](ADR-014-azure-phase5-architecture.md) | Phase 5 on Azure: lean, keyless, scale-to-zero, torn down after the trial | Accepted (2026-12-26), built (2026-12-29) |
| [ADR-015](ADR-015-phase6-fastapi-react-app.md) | Phase 6 app: FastAPI + React/TypeScript, demo-user picker, hybrid AI key | Accepted (2026-12-30) |
| [ADR-016](ADR-016-web-hosting.md) | Web hosting: Azure Container Apps during the trial, a free host after it | Accepted (2026-12-31), not launched |
