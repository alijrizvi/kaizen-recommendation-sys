"""Run the Kaizen API locally (Phase 6.1). Docs at http://127.0.0.1:8000/docs

Usage: uv run python scripts/serve_api.py [--gold data/03_processed] [--port 8000]
"""

import argparse

import uvicorn

from kaizen.api import create_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold", default="data/03_processed")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(create_app(args.gold), host="127.0.0.1", port=args.port)
