# ADR-007 · SPEC vs guardrails: separate files, one source of truth each

- **Status:** Accepted
- **Decision:** `docs/SPEC.yaml` holds **business invariants** (rules true everywhere:
  data, models, recommendations). `config/guardrails.yaml` holds **runtime AI checks**
  (agent inputs, tool calls, outputs) and *references* SPEC rules instead of copying
  them. Enforcement code will live in `src/kaizen/guardrails.py`.
- **Why:** Rules that apply beyond the agent (e.g., model promotion) don't belong in an
  AI-only file; one definition per rule prevents drift.
