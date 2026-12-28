"""Push or pull one lake layer to/from Azure (Phase 5.2). Thin wrapper over kaizen.cloud.

Usage:  uv run python scripts/lake_sync.py push|pull --layer silver|gold|index [--lake data]
The storage account comes from AZURE_STORAGE_ACCOUNT (the pipeline looks it up after a keyless
Azure login). Without it the command does nothing, so the pipeline still runs without Azure.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from kaizen.cloud import LAYERS, adls_fs, pull, push


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["push", "pull"])
    parser.add_argument("--layer", choices=sorted(LAYERS), required=True)
    parser.add_argument("--lake", type=Path, default=Path("data"))
    args = parser.parse_args(argv)
    account = os.environ.get("AZURE_STORAGE_ACCOUNT", "").strip()
    if not account:
        out = {"skipped": "no Azure lake configured"}
    else:
        fs = adls_fs(account)
        out = (push if args.action == "push" else pull)(args.lake, args.layer, fs)
    print(json.dumps(out))
    if args.action == "pull" and "missing" in out and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:     # lets the workflow fall back to its cache
            f.write(f"missing={'true' if out['missing'] else 'false'}\n")
    return out


if __name__ == "__main__":
    main()
