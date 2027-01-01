# CLAUDE.md: rules for coding agents in this repo

Kaizen is a personal tech-buying copilot: a recommender with anomaly detection, demand
elasticity and causal inference, plus an agentic analytics layer. Owner: Ali Rizvi.

## Read before planning (only what the task needs)
- `docs/PRD.md`: what we build and why
- `docs/ARCHITECTURE.md`: how it fits together
- `docs/adr/`: decisions you must not undo (one file per ADR; index in README.md)
- `docs/SPEC.yaml`: invariants (INV-xx) and stop conditions
- `docs/DATA_ENGINEERING_STANDARDS.md`: rules for every pipeline (Bronze/Silver/Gold + RAG)
- `semantic/metrics.yml`: the only source of metric definitions
- `config/guardrails.yaml`: runtime AI checks

## Commands
- `uv sync` · `uv run pytest` · `uv run ruff check .`
- Agent tools (read-only MCP server): `KAIZEN_GOLD=data/03_processed uv run kaizen-mcp`
- Build the review index (RAG): `uv run python scripts/build_review_index.py`
- Golden evals: replayed in `uv run pytest` (free); record with `scripts/record_evals.py` (real API, by hand; see `evals/README.md`)
- Feedback: `uv run python scripts/feedback.py rate <trace_id> up|down "note"` · `... report --drafts evals/candidates.yaml`
- Azure (ADR-014): infra as code in `infra/` (Bicep), deployed by `.github/workflows/infra.yml` with OIDC; see `infra/README.md`. Never put Azure keys anywhere.
- Pipeline image: `docker build -t kaizen-pipeline .` (built + smoke-tested on every PR by `image.yml`; pushed to ACR from main). Never copy `.env` or `data/` into an image (`.dockerignore`).
- Weekly Azure job (lean refresh, ADR-014): `python scripts/weekly_job.py` in the image; run it now from Actions → "Weekly job (run now)".
- Promotion gate (INV-02): `uv run python scripts/promotion_gate.py --eval reports/recs_eval.json` (exit 3 = champion held, batch quarantined).
- Alerts + what to do (5.6): `docs/RUNBOOK.md`. Alert email comes from the `ALERT_EMAIL` GitHub secret; fire drill = Weekly job (run now) with `drill` ticked.
- Web API (Phase 6, ADR-015): `uv run python scripts/serve_api.py` → http://127.0.0.1:8000/docs (read-only; logic in `kaizen.api`). After any API change: `uv run python scripts/export_openapi.py` (CI fails if `contracts/openapi.json` is stale). Then `cd web && npm run generate:api` (CI fails if `web/src/api/types.ts` is stale; never edit it by hand).
- Web app (Phase 6, `web/`, Node 24.15+): `cd web`, then `npm ci` · `npm run dev` · `npm run lint` · `npm test` · `npm run build` (type-checks first). TypeScript stays on 5.9.x: `openapi-typescript` needs `^5.x`.
- Whole app on made-up data, no key or cost: `cd web && npm run build && cd ..`, then `uv run python scripts/demo_site.py` → http://127.0.0.1:8100. Browser + accessibility tests: `cd web && npm run e2e` (uses installed Chrome).
- Public demo on GitHub Pages: `cd web && npm run build:demo`; published from main by `pages.yml`. If the Ask examples change, update `EXAMPLE_QUESTIONS` in `kaizen.demo` too.
- Production server: `uv run python scripts/serve_api.py --web web/dist`. Hosting is decided but not launched (ADR-016): never deploy it without the owner's go-ahead.
- The UI's look (geometric tiles, palette, 8px grid) lives in `web/src/index.css` and `web/src/GeoArt.tsx`; reuse them.
- Ask the agent (real API, needs `OPENAI_API_KEY` in env; provider in `config/agent.yaml`): `uv run python scripts/ask.py "question"`

## Rules
1. **Spec first.** Never invent schemas, metrics or business rules. If missing, stop and ask.
2. **Deterministic math.** SQL/Python compute every number; the LLM never calculates.
3. **No self-grading.** Tests encode invariants from SPEC.yaml; don't weaken a test to pass.
4. **Bare minimum first.** Smallest working vertical slice; no speculative features.
5. **Vertical slices + deep modules.** Small public interfaces; private `_files`.
6. **Template conventions (ADR-006).** Logic in `src/`, thin `scripts/`, notebooks import
   from `src/`, `data/01_raw` is immutable.
7. **One slice per session.** Open a PR per slice; keep diffs small.
8. **Ask before** adding a dependency, a paid service or an external API.

## Off-limits
- Never read or edit `.env` or anything under `data/` (also enforced in `.claude/settings.json`).
- Never log raw PII or savings values (INV-05).

## Skills to use
- `tdd`: red → green → refactor for every slice.
- `review-in-fresh-context`: review each finished slice before merging.
- `senior-dev-change-review`: before changing schemas, the semantic layer or pipelines.
