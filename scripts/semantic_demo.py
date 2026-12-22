"""Query every active governed metric on Gold (top 5) and save the results with receipts.

Usage:  uv run python scripts/semantic_demo.py --out reports/semantic_demo.json
Runs in the pipeline so the semantic layer is exercised on real data every run.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from kaizen.pipeline import LakePaths
from kaizen.semantic import ComingSoonError, catalog, query_metric


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lake", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    gold = LakePaths(args.lake).gold
    report = {"catalog_version": catalog()["version"], "metrics": {}}
    for m in catalog()["metrics"]:
        start = time.perf_counter()
        try:
            res = query_metric(gold, m["name"], top_n=5)
        except ComingSoonError as err:
            report["metrics"][m["name"]] = {"status": "coming_soon", "message": str(err)}
            continue
        receipt = {k: v for k, v in res.receipt.items() if k != "sql"}
        report["metrics"][m["name"]] = {
            "seconds": round(time.perf_counter() - start, 3),
            "top": [{k: r.get(k) for k in ("product_name", "category", "display", "n")} for r in res.rows],
            "receipt": receipt,
        }
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
