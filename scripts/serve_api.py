"""Run Kaizen locally or in the web container.

Usage: uv run python scripts/serve_api.py [--gold data/03_processed] [--port 8000]
           API only, for development (Vite serves the pages). Docs at http://127.0.0.1:8000/docs
       uv run python scripts/serve_api.py --web web/dist
           The built web app at / and the API at /api (run `npm run build` in web/ first)
"""

import argparse
from pathlib import Path

import uvicorn

from kaizen.api import create_app, create_site

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold", default="data/03_processed")
    parser.add_argument("--web", type=Path, help="folder with the built web app")
    parser.add_argument("--budget", type=Path, default=Path("logs/ask_budget.sqlite"), help="spend ledger (INV-18)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    app = (create_site(args.gold, args.web, budget_path=args.budget) if args.web
           else create_app(args.gold, budget_path=args.budget))
    uvicorn.run(app, host=args.host, port=args.port)
