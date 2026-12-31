"""Write the API contract to contracts/openapi.json (Phase 6.2). CI fails if it's stale.

Usage: uv run python scripts/export_openapi.py
The frontend generates its TypeScript types from this file.
"""

import json
from pathlib import Path

from kaizen.api import openapi_schema

if __name__ == "__main__":
    out = Path("contracts/openapi.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(openapi_schema(), indent=2, sort_keys=True) + "\n")
    print(f"wrote {out}")
