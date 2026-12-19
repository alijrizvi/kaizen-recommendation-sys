# ADR-005 · LLM access: subscription for development, API or local model for runtime

- **Status:** Proposed
- **Decision:** Development uses Claude Code (Pro plan) inside Cursor, with no API key
  needed for coding. The app's own agent at runtime needs either an API key (stored in
  `.env`, never committed) or a local model.
- **Trade-offs:** API calls cost money; local models are free but weaker.
- **Constraint:** Model choice is config, never hard-coded.
