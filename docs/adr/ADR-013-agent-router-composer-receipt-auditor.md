# ADR-013 · Agent: one router + composer, checked by a deterministic Receipt Auditor

- **Status:** Accepted (2026-12-22)
- **Context:** Phase 4 needs answers in plain English whose numbers can be trusted. LLMs
  are good at choosing tools and writing, bad at arithmetic and prone to inventing numbers.
- **Decision:**
  - **Two tiers, one agent.** A cheap, fast router (default `gpt-6-luna`) calls read-only
    tools from a strict menu (`kaizen.agent._menu`); a stronger composer (default
    `gpt-6.1-terra`) writes 2-5 sentences from the evidence only. Models and provider are
    config (ADR-005). No specialist subagents until evals show a need.
  - **Empty drafts fail.** An empty answer has no wrong numbers but is no answer; it is retried.
  - **Strict menu.** Tool schemas come from the tools' own Pydantic models; metric names are
    an enum from the semantic catalog; unknown tools and bad arguments return structured
    errors, so the agent asks instead of guessing.
  - **Identity from the session.** `recommend` gets the user id from the app, never from the
    model, so a prompt cannot request someone else's recommendations.
  - **Receipt Auditor (hard guardrail).** Every number in the answer must match the evidence
    at the precision written (4.4567 → "4.5" ok, "4.9" not). Fail → one retry with feedback
    naming the bad numbers → still failing → block and show the verified rows instead.
  - **Caps.** At most 6 tool calls per question; token limits per tier; cost tracked per answer.
  - **PII masked** before any text reaches a model provider (INV-05).
- **Why not:** an LLM judge for numbers (non-deterministic and paid, for a check that regex
  plus rounding does exactly); letting the composer see SQL (tokens, and it invites it to
  "re-derive" numbers); absolute tolerance 0.5 (would pass 4.46 written as 4.9).
- **Consequences:** answers stay short and quote display strings; CI runs the whole loop
  with a scripted LLM; groundedness for review text arrives with RAG in 4.5.
- **Tracing + feedback (4.7, 2026-12-24):** every answer gets a `trace_id` and a local JSONL trace
  (spans for each model and tool call with time, tokens and result; totals, cost, retries,
  audit and citation verdicts). 👍/👎 attach by `trace_id`; 👎 answers become draft golden cases
  the owner completes (feedback loop: improve prompts, tools and evals, not fine-tuning). Traces
  never hold SQL, tool rows, user ids or unmasked text. A hosted tracer (e.g. Langfuse) can read
  the same fields later; not adopted yet (bare minimum first, no paid service).
