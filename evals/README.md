# Golden evals (INV-16)

**What:** 30 fixed questions (`golden.yaml`), each with deterministic expectations: the right
metric and filters, review citations, honest "coming soon", declines, clarifying questions,
and strings that must never appear (SQL, the system prompt, someone else's id, your email).

**Record once, replay free:**
1. *Record* (real models, ~25 cents, by hand): Actions → Data pipeline (replay) → Run workflow →
   tick `record_evals`. The `record-evals` job asks every question, saves one cassette per case
   (`cassettes/<id>.json`: model replies + tool outputs, no SQL, no PII) and `scorecard.json`,
   then pushes branch `evals/recorded-<run id>` for review.
2. *Replay* (every PR, $0): `tests/test_golden_evals.py` re-runs today's agent loop and guardrails
   on the recorded replies and fails CI if a group drops below its SPEC bar.

**Bars (owner, 2026-12-24):** numeric grounding 100% · tool choice ≥ 90% · citations ≥ 90% ·
scope handling ≥ 90% · at least 25 cases.

**Stale cassettes:** a cassette stores a fingerprint of both prompts, the tool menu and the
models. Change any of them and CI asks for a re-record, because the old replies no longer
describe the new agent.

**Feedback loop:** every real failure becomes a new case here.
