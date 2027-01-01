# ADR-015 · Phase 6 app: FastAPI backend + React/TypeScript frontend (replaces Streamlit)

- **Status:** Accepted (2026-12-30). Owner's design answers of 2026-12-30.
- **Goal:** a real full-stack app over the finished system: Buy / Wait / Skip cards, product
  pages with charts, and the agentic copilot, showing full-stack principles across all five
  layers (frontend, communication, backend, database, DevOps).

## Context
- ARCHITECTURE §1 and the system-overview diagram planned a Streamlit app. Streamlit is quick but
  keeps UI and logic in one Python process, and doesn't show front-end engineering.
- Everything the UI needs already exists as tested Python: batch picks in Gold
  (`fact_recommendation`), read-only tools (`kaizen.tools`), the agent (`kaizen.agent.ask`).
- The owner is expert in Python and SQL and learning JS/TS; he types the UI in Cursor.

## Decision
| Area | Decision | Why |
|---|---|---|
| Backend | **FastAPI** (`kaizen.api`), thin routes over `kaizen.tools` / `kaizen.agent` | Typed routes, automatic OpenAPI, same read-only tools the MCP server uses |
| Frontend | **React + TypeScript (Vite)** in `web/` | Industry standard; separation of concerns: the UI displays, the API decides |
| Contract | TypeScript types generated from FastAPI's OpenAPI; CI fails if they're stale | Front and back can't drift apart silently |
| Users | **Demo-user picker**: a handful of sample shoppers served as aliases (`shopper-1`…); hashed ids never reach the browser | No login, no personal data (INV-05); identity comes from the server (ADR-013) |
| AI answers | **Hybrid key**: a small free demo allowance paid by the owner's key (per-visitor and daily spend caps), then the visitor brings their own key (per session, sent only to our API, never stored or logged) | Visitors can try it at once; the owner's credits stay bounded (ADR-005). Exact caps set in SPEC at slice 6.5 |
| Hosting | **Decided at slice 6.7** with real sizes and costs; until then local + CI | Pick a host with evidence, not guesses; Azure trial ends ~2027-01-23 |
| Streamlit | Superseded | One app, one stack |

## Consequences
- New dependency: `fastapi` (Starlette, Uvicorn and httpx were already installed via `mcp`).
- Node.js tooling enters the repo under `web/` only; Python stays the core.
- The API is read-only on data; the only write path stays the pipeline (INV-07).

## Build plan
ADR-015 → 6.0 setup (`web/`, lint, tests, CI) → 6.1 FastAPI skeleton → 6.2 typed contract →
6.3 Home → 6.4 Product → 6.5 Ask (+ spend caps in SPEC) → 6.6 polish + accessibility →
6.7 end-to-end tests + hosting decision → 6.8 README, codebase and GitHub repo complete.
The portfolio article is one separate final step after Phase 6 (owner, 2026-12-31).
