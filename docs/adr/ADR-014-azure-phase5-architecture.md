# ADR-014 · Phase 5 on Azure: lean, keyless, scale-to-zero, torn down after the trial

- **Status:** Accepted (2026-12-26); built 2026-12-28/29 (slices 5.1-5.7, see ARCHITECTURE §7). Owner's design review of 2026-12-24/26; resolves the open
  "where does the lake live between runs" question from Phase 2.
- **Goal:** run the weekly pipeline in Azure on a schedule and keep the lake between runs, with no
  stored keys and a $0 bill (Azure free account, $200 credit until about 2027-01-23).

## Context
- Today the lake is rebuilt on a GitHub runner every run; the review index alone takes 21-50 min
  to rebuild when its cache misses.
- The owner targets Cloud Solutions Architect and Data/AI Architect roles, so the design must show
  Well-Architected reasoning, not just services.
- Constraints: $0 inside the trial, nothing installed on the owner's MacBook, the repo must keep
  working after the trial ends, and no AI agent may hold cloud credentials.

## Requirements (owner)
- Weekly batch, run at night (heavy work off business hours).
- Never: sensitive-data leaks, surprise bills, data shown to users without row-level rules and
  least-privilege access, internal/admin data reaching anyone outside the owner.
- Only the owner signs in to Azure. Customers use the product, never the cloud.

## Decision

| Need | Azure service | Why |
|---|---|---|
| One unit to create and delete | Resource group `rg-kaizen` | One-command teardown; roles scoped to it |
| Lake kept between runs | Storage account with hierarchical namespace (**ADLS Gen2**), containers `bronze`, `silver`, `gold` | Same Parquet files and review index move as-is; locally redundant storage; blob soft delete |
| Container image | **Azure Container Registry (ACR)**, Basic tier | Pulled by managed identity (no registry password); covered by the credit |
| Weekly compute | **Container Apps Job** (consumption plan, cron schedule at night) | Real cloud compute that scales to zero between runs |
| Secrets | **Key Vault** (RBAC mode) | OpenAI key read at run time by managed identity, never in code |
| Job identity | **User-assigned managed identity** | Reads Key Vault, reads/writes storage, pulls from ACR: nothing else |
| Deploy identity | **GitHub Actions via OIDC** (federated credential on an Entra identity) | Keyless deploys; scoped to `rg-kaizen`; only acts on merged code |
| Infrastructure | **Bicep** files in `infra/`, deployed by a workflow | Reproducible create, update and delete |
| Logs and alerts | **Log Analytics + Azure Monitor** alert on job failure | A failed run tells the owner; runbook in `docs/` |
| Spend | Cost Management budget with alerts at 1% (done by the owner) | The smoke detector |

**Kept as is (not moved to Azure):**
- The **semantic layer** stays in code (`semantic/metrics.yml` + compiler): one tested definition of
  every metric. A Power BI / Fabric semantic model needs Fabric capacity (a separate, billed
  service) and would duplicate definitions; Fabric can read the same Gold Parquet later.
- **GitHub Actions** stays the control room: CI, image build, deploys, evals.
- **OpenAI** stays the model provider (ADR-005); the LLM seam could point at Azure OpenAI later.

## Security model
- **Two planes, never mixed.** Admin plane = Azure roles (owner only + the GitHub deploy identity).
  Data plane = the product (Phase 6), where each user sees only their own rows, with identity from
  the session (row-level rules), never from the model.
- **No AI agent holds Azure credentials.** Claude works through PRs the owner merges; the workflow
  identity, not Claude, touches Azure.
- Storage shared-key access disabled (Entra sign-in only); no public blob access; secret scanning on
  the repo; PII masking and no-SQL traces unchanged (INV-05).

## Well-Architected summary
| Pillar | Decision |
|---|---|
| Reliability | Idempotent job with retries; blob soft delete; Bronze replayable (RPO = one week, RTO = one run) |
| Security | OIDC + managed identity, Key Vault, roles on one resource group, storage keys off, secret scanning |
| Cost | Consumption job scales to zero, runs at night, locally redundant storage, budget alerts, teardown |
| Operational excellence | Bicep, deploy through CI, failure alerts, runbook |
| Performance | Parquet, index reused across runs, right-sized job CPU/memory |

## Options considered
| Decision | Chosen | Alternative | Why not the alternative |
|---|---|---|---|
| Compute | Container Apps Job | Keep GitHub Actions as the only runner | No cloud compute or identity story; lake still rebuilt |
| Registry | ACR | GitHub Container Registry (free) | Pulling with a managed identity is the skill worth showing; credit covers ACR |
| Semantic model | Our code layer | Fabric / Power BI semantic model | Billed capacity, duplicated definitions |
| After the trial | Let Azure switch off; repo runs locally + on GitHub (`LAKE=local\|adls`) | Upgrade to pay-as-you-go for a live demo | $0 stays $0; Phase 6 hosting decided separately |
| Freshness | Weekly batch | Hourly/real-time | Cost and complexity; prices/reviews don't need it. Mitigation later: daily checks only for products a user watches (price-history add-on) |

## What changes at 100x
DuckDB on one machine → a Fabric or Databricks lakehouse; weekly full runs → incremental and
event-driven for watched items; API autoscaling with caching; RAG on Azure AI Search; private
endpoints and per-tenant isolation; a model registry service.

## Done means (owner's checks)
1. Secret scanning passes and no key appears in code, logs or traces.
2. A scheduled run writes Gold (star schema) to ADLS, and the next run reuses it.
3. Cost Management shows $0 billed (credit only) through the trial.

## Build plan (one PR per slice)
5.1 Foundations (Bicep: resource group, storage, Key Vault, identity; OIDC set up once by the owner
in Azure Cloud Shell) → 5.2 lake persistence (`LAKE=adls`) → 5.3 Docker image + ACR → 5.4 weekly
Container Apps Job → 5.5 model promotion gate (INV-02) → 5.6 alerts + runbook → 5.7 teardown + docs.

## Amendments (owner, 2026-12-28, slices 5.3-5.4)
- **Registry push uses AcrPush, not Contributor.** Registries in RBAC mode honor only the AcrPush /
  AcrPull data roles for images, so the GitHub identity got AcrPush on the registry and the
  deployer's allowed-roles condition grew from 3 to 4 roles.
- **The weekly job is a lean refresh.** The job gets at most 4 vCPU / 8 GiB (workload-profiles
  Consumption; consumption-only environments stop at 2 / 4), so it runs only production steps:
  download, Bronze/Silver/Gold, category audit, drift, batch scores, review index, lake push.
  Research steps (ablation, synthetic attacks, causal study, notebook) stay on GitHub's runner.
- **No secret in Key Vault yet.** The weekly pipeline never calls an LLM, so the OpenAI key moves
  to Phase 6 (the API that answers questions). The vault exists, empty, and the job can read it.
- **Logs are keyless.** The environment sends logs through a diagnostic setting (`azure-monitor`),
  not the Log Analytics shared key; 30-day retention and a 0.1 GB/day cap keep it free.
- **Promotion gate (5.5, INV-02).** The champion's scores live in `gold/registry/champion.json`;
  every refresh (weekly job and GitHub pipeline) evaluates the served model, and NDCG@5 or
  precision@5 dropping more than 10% holds the champion: nothing live is pushed that week, the
  candidate's scores and picks go to `gold/quarantine/`, and the run fails (exit 3) for review.
  The registry is pushed last, so a champion is crowned only after the lake it describes.
- **Alerts (5.6).** One metric alert on the job's failed executions (a held model also fails the run)
  emails the owner through an action group; the address is a GitHub secret passed as a `@secure()`
  parameter, never in the repo or deployment history. Activity-log and budget alerts stay free; this
  rule monitors one time series. `docs/RUNBOOK.md` says what to do for each alert.

