# Kaizen: Product Requirements Document (PRD)

> **Status:** Draft v0.1 (Phase 0) · **Owner:** Ali Rizvi · **Last updated:** 2026-12-16
> Open items are marked **[OPEN]** and tracked in `docs/adr/`.

## 1. Vision

*Kaizen* (改善, "continuous improvement") is a personal tech-buying copilot. It helps a
person get a little better every day by making **better, affordable decisions** about the
modern, productivity-raising products they buy (e.g., a reMarkable-style digital notepad)
without overspending on self-improvement.

**One-line pitch:** a recommender that tells you *what* to buy, *when* to buy it, and
*when not to*.

## 2. Problem

Young adults face a flood of tech products, fake deals and scam listings. Generic
"bestseller" lists ignore their needs, budget and timing. The result is overspending,
buyer's remorse, or missing a product that would genuinely help.

## 3. Target users

- **Primary:** college students and early-career professionals who earn some
  independent income and are into modern tech and productivity products.
- **v1 age floor: 18+** (confirmed). High-school users are excluded in v1
  because the app collects budget/savings inputs, and collecting financial data from
  minors raises privacy and consent obligations a solo project should not take on.

## 4. The decision Kaizen supports

For a given user and product: **Buy now · Wait (a better price is likely) · Skip
(poor fit, unaffordable or suspicious).**

## 5. Core capabilities (the 4 pillars)

| Pillar | v1 scope (bare minimum) | DLC (later) |
|---|---|---|
| **Recommendation** | Onboarding questionnaire (needs, budget, use cases) → cold-start content/knowledge-based recs → hybrid with collaborative filtering from review interactions | Dynamic preference updates over time; 3 viewer "modes" |
| **Anomaly detection** | **Scam / suspicious listing alerts:** price far below market, review bursts, suspicious review patterns | Niche "hidden gem" detection (handled as *serendipity* in ranking, not as an anomaly) |
| **Demand elasticity** | Price tracking + how demand responds to price, by category and season **[depends on ADR-003 data source]** | Cross-platform price comparison |
| **Causal inference** | Product-level: *does a discount or sale event cause a lasting demand rise or just a spike?* | Personal "what drives my spending" analysis from the user's own purchase history (needs the user's data and consent) |

## 6. Functional requirements (v1)

- **FR-01** Ingest product, price and review data on a schedule (polling) into Bronze.
- **FR-02** Clean, standardize and deduplicate into Silver; model a Gold star schema.
- **FR-03** Define all KPIs once in `semantic/metrics.yml`.
- **FR-04** Onboarding questionnaire captures needs, use cases and a budget.
- **FR-05** Return top-5 recommendations with a Buy / Wait / Skip label and a reason.
- **FR-06** Flag suspicious listings and exclude flagged items from the top-5.
- **FR-07** Estimate price elasticity per category; feed the "Wait" signal.
- **FR-08** Agent copilot answers questions ("Is this a good deal?") via the semantic
  layer and RAG over product text, with every number verified against tool receipts.

## 7. Non-functional requirements

- **NFR-01** Python + SQL core; local-first (DuckDB + Parquet); Docker; GitHub Actions CI/CD.
- **NFR-02** Weekly data refresh with data-quality gates and failure alerts.
- **NFR-03** Recommendation API p95 latency < 500 ms (excluding LLM calls).
- **NFR-04** No raw PII stored or logged; budget inputs stay on the user's side of the
  boundary (see `docs/SPEC.yaml`).
- **NFR-05** 100% of numeric claims in agent answers pass the Receipt Auditor.

## 8. Success metrics

- **Primary (offline):** NDCG@5 of the hybrid recommender vs a popularity baseline.
  Target: ≥ 10% relative lift (confirmed; meaningful but realistic for a hybrid over a popularity baseline).
- **Decision quality:** "Wait" precision: share of "Wait" calls where the price
  actually dropped within 30 days.
- **Guardrails:** zero flagged items in any top-5; catalog coverage ≥ 20% of eligible
  products; popularity-bias cap respected.
- **Anomaly:** recall ≥ 80% on injected synthetic scam listings.

## 9. Out of scope (v1)

Checkout or purchasing; storing payment details; users under 18; non-tech categories;
personal causal analysis (DLC).

## 10. Risks & assumptions

- **Data access (resolved in ADR-003):** Retailer APIs restrict caching; Amazon's PA-API is
  retired; Temu has no public product API; scraping retail sites violates their terms.
  See ADR-003.
- Elasticity needs price *and* demand over time; free sources rarely provide both.
- The affordability rule (SPEC) is a **hypothesis**, not a researched fact, and is
  configurable.

## 11. Backlog (post-Phase 3)

- **Rounding-aware ratings (Phase 6 app):** rank and display on the exact average rating
  (e.g. 4.26, not "4.5 stars") and a Bayesian (review-count weighted) average, never on
  Amazon's rounded stars, so rounding luck cannot lift a product. Keep the bunching check
  as a fake-review warning. Source: slice 3.8 (star-rating RDD, real data inconclusive).
- **Toggleable visuals in the app:** reuse `kaizen.viz` charts (Plotly) in the web app.

