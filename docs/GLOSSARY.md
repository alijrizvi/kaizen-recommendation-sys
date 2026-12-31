# Glossary (ubiquitous language)

> Plain-English meanings shared by people, code and AI agents.
> KPI entries will be generated from `semantic/metrics.yml` once it is finalized.

| Term | Meaning |
|---|---|
| **Kaizen** | Continuous improvement: small, steady, affordable upgrades. The project's philosophy. |
| **Strong Buy / Buy / Wait / Skip** | Kaizen's advice on a product, with a reason (SPEC INV-17). It informs the shopper's decision; it doesn't make it. |
| **Bronze / Silver / Gold** | Raw immutable data · cleaned and conformed data · business-ready star schema. |
| **Semantic layer** | The one place where metrics, dimensions and joins are defined (`semantic/metrics.yml`). |
| **Anomaly gate** | The step that flags suspicious listings or reviews before they reach Gold, training or recommendations. |
| **Demand proxy** | A stand-in for unit sales (e.g., review velocity, best-selling rank). Always labeled as a proxy. |
| **Receipt** | A bounded JSON result from a tool, with provenance (query, row count, timestamp). |
| **Receipt Auditor** | Guardrail that checks every number in an AI answer against receipts. |
| **Scope gate** | Guardrail that checks a question is in scope and specific enough, or asks to clarify. |
| **As-of** | The snapshot time a price belongs to (daily, 00:01 local). |
| **DLC** | A later expansion added after the bare-minimum version ships. |
