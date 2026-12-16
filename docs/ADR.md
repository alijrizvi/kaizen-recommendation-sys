# Architecture Decision Records (Decision Log)

> One entry per significant decision. Format: **Status · Context · Decision · Why ·
> Trade-offs · Constraint (what future agents must never violate).**
> Statuses: `Proposed` → `Accepted` → `Superseded`.

---

## ADR-001 · Target audience: young adults and early-career professionals

- **Status:** Accepted (age floor 18+ confirmed 2026-12-16)
- **Context:** Kaizen recommends modern, productivity-raising tech purchases.
- **Decision:** Target college students and early-career professionals with some
  independent income, interested in contemporary tech. v1 requires users to be 18+.
- **Why:** This group is most likely to be learning, upgrading tools and price-sensitive,
  which is where better buying decisions matter most.
- **Trade-offs:** Misses higher-earning, late-career buyers who also love modern tech.
  Excluding under-18s narrows reach but avoids collecting financial data from minors.
- **Constraint:** Never collect budget or savings data from users under 18.

## ADR-002 · Architecture pattern: Medallion + Semantic Layer + single-agent harness

- **Status:** Accepted (amended)
- **Context:** The project must show modern, industry-standard data and AI design
  without over-engineering a solo project.
- **Decision:** Medallion data architecture (Bronze → Silver → Gold star schema), a
  governed semantic layer, and an agentic analytics layer that starts as **one agent
  with strong tools**. Up to **3 specialist sub-agents** is a ceiling for later DLC,
  added only if separation of duties is needed.
- **Why:** Industry-standard and explainable; a single agent is cheaper, faster and
  easier to debug.
- **Trade-offs:** Medallion + semantic layer add upfront work. Guardrails could feel
  strict for a solo project, so they start strict and are tuned using the golden eval
  set's false-block rate.
- **Note:** Agents are *evaluated* against the golden eval set, not *trained* on it.
  Using eval questions for tuning prompts would leak the test.
- **Constraint:** No sub-agent is added without a new ADR stating why one agent failed.

## ADR-003 · Primary data source

- **Status:** Accepted
- **Context:** Kaizen needs products, prices over time, interactions (for CF) and
  review text. Constraints found during research (Dec 2026):
  - Amazon's PA-API has been retired; the Creators API is for Associates (affiliate)
    members.
  - Temu has no public product API; scraping retail sites breaks their terms.
  - Best Buy's free Developer API covers tech products (prices, sale flags, best-selling
    rank, reviews) but restricts caching to temporary use, which limits building a
    stored price history.
  - Amazon Reviews '23 (McAuley Lab, UCSD) is a large research dataset with
    electronics reviews (user–item interactions) and item metadata, including price at
    crawl time. Static, no live refresh.
- **Options:**
  1. **Amazon Reviews '23 (Electronics) + live Best Buy lookups at serving time.**
     CF + anomaly on reviews; live "on sale now" checks without storing price history.
     Elasticity is weaker (cross-sectional).
  2. **Option 1 + a paid price-history API (e.g., Keepa)** for real elasticity.
     Small monthly cost; verify terms.
  3. **Static retail dataset with real prices and quantities** (e.g., Olist
     e-commerce, electronics categories). Good elasticity, weak CF, not tech-focused,
     non-commercial license.
- **Decision (2026-12-16):** **Option 1.** Amazon Reviews '23 (Electronics) is the
  historical backbone for interactions, review text and anomaly detection. Best Buy's
  Developer API provides live price and sale checks at serving time, cached only
  temporarily per its terms. A paid price-history API (Option 2) stays available as DLC
  if elasticity estimates are too weak.
- **Why:** Free, legal, tech-focused, and covers recommendations, anomaly detection and
  RAG well.
- **Trade-offs:** Elasticity is cross-sectional (across similar products) rather than a
  true price time series; the historical data is static, so the weekly refresh mainly
  covers live prices.
- **Scope note:** Fashion and other non-tech categories are DLC (PRD §9).
- **Constraint (any option):** No scraping of sites whose terms forbid it; every source
  and license is recorded in `docs/LEGAL.md`.

## ADR-004 · Local-first stack; Microsoft Fabric optional

- **Status:** Proposed
- **Context:** Fabric offers a 60-day free trial, then paid capacity billed while the
  capacity runs. It works in a browser on a Mac; Power BI Desktop is Windows-only.
- **Decision:** Build on DuckDB + Parquet + Python locally and in CI. Fabric is optional
  for a later showcase (e.g., mirroring Gold into a Fabric lakehouse during a trial).
- **Why:** Zero cost, reproducible in CI, and no lock-in.
- **Trade-offs:** Fabric on a résumé is a strong enterprise signal; local-first shows
  less "big cloud".
- **Amendment (2026-12-16):** Add an optional **cloud publish target** after local DuckDB:
  Gold tables are published to Azure SQL Database (free offer) and/or a Fabric lakehouse
  during a trial. Local DuckDB stays the system of record for development and CI.
- **Constraint:** Core pipelines must run without any paid service.

## ADR-005 · LLM access: subscription for development, API or local model for runtime

- **Status:** Proposed
- **Decision:** Development uses Claude Code (Pro plan) inside Cursor, with no API key
  needed for coding. The app's own agent at runtime needs either an API key (stored in
  `.env`, never committed) or a local model.
- **Trade-offs:** API calls cost money; local models are free but weaker.
- **Constraint:** Model choice is config, never hard-coded.

## ADR-006 · Keep the Vourakis template conventions

- **Status:** Accepted
- **Decision:** Keep the template's `src/` package layout, thin `scripts/`, notebooks
  that import from `src/`, and numbered data folders, mapped to Medallion:
  `data/01_raw` = Bronze · `data/02_interim` = Silver · `data/03_processed` = Gold ·
  `data/04_predictions` = model outputs.
- **Why:** Proven MLOps structure; avoids reinventing conventions.
- **Constraint:** `data/01_raw` is immutable.

## ADR-007 · SPEC vs guardrails: separate files, one source of truth each

- **Status:** Accepted
- **Decision:** `docs/SPEC.yaml` holds **business invariants** (rules true everywhere:
  data, models, recommendations). `config/guardrails.yaml` holds **runtime AI checks**
  (agent inputs, tool calls, outputs) and *references* SPEC rules instead of copying
  them. Enforcement code will live in `src/kaizen/guardrails.py`.
- **Why:** Rules that apply beyond the agent (e.g., model promotion) don't belong in an
  AI-only file; one definition per rule prevents drift.
