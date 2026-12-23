# ADR-005 · LLM access: subscription for development, API for runtime

- **Status:** Accepted (2026-12-22), was Proposed
- **Decision:** Development uses Claude Code on the Pro plan (no API key needed for coding).
  The app's agent at runtime uses the **Claude API**, billed separately pay-as-you-go through
  a Claude Console account; the Pro plan does not include API usage.
- **Key handling:** `ANTHROPIC_API_KEY` lives only in the environment or a GitHub Actions
  secret; never in code, chat, commits, logs or notebook outputs. A Console spend limit caps cost.
- **Cost control:** CI tests use a scripted stand-in LLM (free, deterministic). Real calls
  run only in the one-question smoke test (skipped when the secret is absent) and, from 4.6,
  the golden eval runs.
- **Trade-offs:** API calls cost money (about half a cent per question); local models are
  free but weaker at tool calling.
- **Constraint:** Model choice is config (`config/agent.yaml`), never hard-coded.
