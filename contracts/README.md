# Contracts

`openapi.json` is the Kaizen API's contract, generated from the FastAPI app (`kaizen.api`):
- Regenerate after any API change: `uv run python scripts/export_openapi.py`
- `tests/test_api.py` fails in CI if this file is stale, so the backend can't change shape silently.
- The frontend (`web/`, Phase 6) generates its TypeScript types from this file.
