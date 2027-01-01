"""Try the whole web app with made-up products and a stand-in AI: no data, key or cost.

Usage: cd web && npm ci && npm run build && cd ..
       uv run python scripts/demo_site.py            # then open http://127.0.0.1:8100
"""

import argparse
import tempfile
from pathlib import Path

import uvicorn

from kaizen.demo import create_demo_site

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--web", type=Path, default=Path("web/dist"))
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        uvicorn.run(create_demo_site(Path(folder), args.web), host="127.0.0.1", port=args.port)
