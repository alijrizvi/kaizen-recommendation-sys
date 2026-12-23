# ADR-005 · LLM access: subscription for development, API for runtime

- **Status:** Accepted (2026-12-22), was Proposed
- **Decision:** Development uses Claude Code on the Claude Pro plan (no API key needed for
  coding). The app's agent at runtime uses a pay-as-you-go **LLM API**, billed separately
  from any chat subscription. Default provider: **OpenAI** (Responses API), because the owner
  already has a key; **Anthropic** stays a one-line config switch.
- **Provider-neutral by design:** the agent builds one neutral transcript; small adapters in
  `kaizen.agent._llm` translate it to each provider's wire format. The same seam can point at
  Azure OpenAI in Phase 5 without touching the agent loop.
- **Key handling:** `OPENAI_API_KEY` (or `ANTHROPIC_API_KEY`) lives only in the shell
  environment or a GitHub Actions secret; never in code, chat, commits, logs or notebook
  outputs. A monthly spend limit on the provider account caps cost.
- **Cost control (owner budget: ~$5 of credits):** CI tests and golden evals use a scripted
  stand-in LLM (free, deterministic). The only real call in CI is a one-question smoke test,
  run **by hand only** (`agent_smoke` input, default off); merges never spend credits. First
  real run (2026-12-23): 9.1k tokens, $0.0046, audit passed.
- **In the app (Phase 6):** users bring their own API key for live answers; Kaizen keeps it
  in the session only and never stores or logs it. Without a key the app still shows the
  deterministic parts (metrics, receipts, batch recommendations).
- **Trade-offs:** API calls cost money (well under a cent per question on the small tiers);
  local models are free but weaker at tool calling.
- **Constraint:** Model choice is config (`config/agent.yaml`), never hard-coded.
