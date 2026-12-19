# ADR-008 · Retrieval vs SQL: deterministic SQL for numbers, vector RAG for text

- **Status:** Accepted (2026-12-19)
- **Context:** Kaizen's copilot answers two kinds of questions:
  1. **Numeric:** "Is this notepad at its 30-day low?", "What's the average rating of
     tablets under $300?"
  2. **Descriptive:** "Do reviewers say the battery lasts a full school day?"
  A single LLM path for both risks invented numbers (hallucinated prices, ratings or
  discounts) and inconsistent metric definitions.

- **Decision:** Split the copilot into two separate paths, chosen by the router:
  - **Numbers → deterministic SQL through the semantic layer.** The agent calls typed,
    read-only tools (`query_metric`, `get_recommendations`) that compile governed metrics
    from `semantic/metrics.yml` into SQL on DuckDB. The tool returns a bounded JSON
    receipt (value, metric definition, row count, as-of timestamp).
  - **Text → vector RAG over Silver review and product text.** Chunk → embed → hybrid
    search (keyword + vector) → rerank → top chunks passed as evidence.
  - The LLM composes the final answer from receipts and evidence only. It never
    calculates.

- **Alternatives rejected:**
  | Option | Why rejected |
  |---|---|
  | **Free-form text-to-SQL** (LLM writes SQL against raw tables) | Ambiguous joins and metric definitions; can't guarantee read-only or bounded queries; hard to test. |
  | **RAG for everything** (embed tables as text) | Retrieves *similar* numbers, not *correct* ones; no aggregation; stale values. |
  | **LLM answers from training knowledge** | Prices and ratings change; no provenance. |

- **Hallucination mitigations:**
  1. **Receipt Auditor:** every number in the answer must match a tool receipt within
     tolerance, or the answer is retried and then blocked (`config/guardrails.yaml`).
  2. **Groundedness check:** every claim taken from text must cite a retrieved chunk,
     or it's flagged as out of bounds.
  3. **Scope gate:** unanswerable or vague questions get a clarifying question instead of
     a guess.
  4. **Golden eval set in CI:** numeric questions with known SQL answers; tracks
     factual pass rate and tool-selection accuracy.

- **Trade-offs:** Two paths are more code than one, and questions outside the semantic
  layer can't be answered until a metric is added (by design). Hybrid questions ("best
  battery under $300") need both tools in one turn, which adds latency.

- **Constraint:** No component may return a number to the user that did not come from a
  deterministic tool receipt. New metrics are added to `semantic/metrics.yml` first, never
  invented in a prompt.
