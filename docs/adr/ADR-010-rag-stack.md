# ADR-010 · RAG stack: LanceDB hybrid search + open-source embeddings and reranker

- **Status:** Accepted (2026-12-19)
- **Context:** The copilot answers descriptive questions from review and product text
  (ADR-008). It needs hybrid search (keyword + vector), reranking, grounding guardrails
  and CI evals, while staying free and local-first (ADR-004).
- **Decision:**
  | Step | Choice |
  |---|---|
  | Embeddings | `bge-small-en-v1.5` (open-source, runs locally and in CI) |
  | Vector store | **LanceDB** (embedded; built-in hybrid search; Parquet-like storage) |
  | Reranker | `bge-reranker-base` cross-encoder on the top ~20 hits |
  | Grounding | Claim-by-claim check against retrieved chunks; unsupported → retry, then caveat |
  | Evals in CI | Retrieval hit-rate@k, faithfulness, scope-gate correctness (LLM mocked) |
- **Alternatives considered:**
  | Option | Why not (for v1) |
  |---|---|
  | ChromaDB | Easiest start and very popular, but hybrid keyword + vector search needs more setup |
  | DuckDB `vss` extension | One engine with Gold, but vector features are less mature |
  | Hosted vector DB / paid embeddings | Cost and lock-in; violates local-first (ADR-004) |
- **Trade-offs:** Smaller community than Chroma; local models are weaker than the best
  paid embedding APIs. Both are swappable behind the retrieval module's interface.
- **Constraint:** Retrieval returns evidence only; numbers always come from SQL tools
  (ADR-008). Synthetic chunks are never retrievable by users (INV-08).
