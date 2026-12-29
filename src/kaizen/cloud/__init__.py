"""Keep the lake in Azure between runs (Phase 5.2, ADR-014).

    fs = adls_fs("stkaizen...")                  # keyless: Azure CLI login (GitHub) or managed identity (Azure)
    push(Path("data"), "gold", fs)               # after a successful run
    pull(Path("data"), "index", fs)              # before the next run: the index is reused, not rebuilt

Works with any fsspec filesystem, so tests use an in-memory one. Only changed files are sent: each
layer keeps a small `_sync.json` of content hashes next to its files. Without an Azure account the
pipeline runs exactly as before (local lake on the runner).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from kaizen.pipeline import LakePaths

__all__ = ["LAYERS", "adls_fs", "pull", "push"]

# layer -> where it lives locally (under the lake root) and in the Bicep containers
LAYERS: dict[str, dict] = {
    "silver": {"local": lambda p: p.silver, "container": "silver", "prefix": "", "exclude": ()},
    "gold": {"local": lambda p: p.gold, "container": "gold", "prefix": "",
             "exclude": ("review_index", "registry", "quarantine")},
    "index": {"local": lambda p: p.gold / "review_index", "container": "gold", "prefix": "review_index", "exclude": ()},
    # INV-02: the champion's scores (moved last, only after a passed gate) and held candidates
    "registry": {"local": lambda p: p.gold / "registry", "container": "gold", "prefix": "registry", "exclude": ()},
    "quarantine": {"local": lambda p: p.gold / "quarantine", "container": "gold", "prefix": "quarantine", "exclude": ()},
}
_MANIFEST = "_sync.json"


def adls_fs(account: str):
    """ADLS Gen2 as a filesystem, signed in with Entra ID only (storage keys are disabled)."""
    import adlfs
    from azure.identity import DefaultAzureCredential

    return adlfs.AzureBlobFileSystem(account_name=account,
                                     credential=DefaultAzureCredential(exclude_interactive_browser_credential=True))


def _remote(root: str, *parts: str) -> str:
    """Join a remote path: ADLS paths start at the container ('gold/x'); test roots may be '/tmp-x'."""
    segs = [p.strip("/") for p in parts if p and p.strip("/")]
    base = root.rstrip("/")
    return "/".join([base, *segs]) if base else "/".join(segs)


def _relative(path: str, remote_dir: str) -> str | None:
    """`path` relative to `remote_dir`, whether or not the filesystem returned a leading slash."""
    path, prefix = path.lstrip("/"), remote_dir.strip("/") + "/"
    return path[len(prefix):] if path.startswith(prefix) else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _local_files(base: Path, exclude: tuple[str, ...]) -> dict[str, Path]:
    if not base.exists():
        return {}
    files = {}
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base).as_posix()
        if p.is_file() and rel.split("/")[0] not in exclude and p.name != _MANIFEST:
            files[rel] = p
    return files


def push(lake_root: Path, layer: str, fs, *, root: str = "") -> dict:
    spec = LAYERS[layer]
    base = spec["local"](LakePaths(Path(lake_root)))
    remote_dir = _remote(root, spec["container"], spec["prefix"])
    manifest_path = _remote(remote_dir, _MANIFEST)
    try:
        before = json.loads(fs.cat(manifest_path))
    except FileNotFoundError:
        before = {}
    files = _local_files(base, spec["exclude"])
    after, uploaded, skipped, sent = {}, 0, 0, 0
    for rel, path in files.items():
        digest = _sha256(path)
        after[rel] = digest
        target = _remote(remote_dir, rel)
        if before.get(rel) == digest and fs.exists(target):
            skipped += 1
            continue
        fs.makedirs(target.rsplit("/", 1)[0], exist_ok=True)
        with path.open("rb") as src, fs.open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
        uploaded += 1
        sent += path.stat().st_size
    with fs.open(manifest_path, "wb") as f:
        f.write(json.dumps(after, indent=1).encode())
    return {"layer": layer, "uploaded": uploaded, "skipped": skipped, "bytes": sent}


def pull(lake_root: Path, layer: str, fs, *, root: str = "") -> dict:
    spec = LAYERS[layer]
    base = spec["local"](LakePaths(Path(lake_root)))
    remote_dir = _remote(root, spec["container"], spec["prefix"])
    try:
        found = [p for p in fs.find(remote_dir) if not p.endswith(_MANIFEST)]
    except FileNotFoundError:
        found = []
    rels = [r for r in (_relative(p, remote_dir) for p in found) if r and r.split("/")[0] not in spec["exclude"]]
    if not rels:
        return {"layer": layer, "downloaded": 0, "missing": True}
    for rel in rels:
        dest = base / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with fs.open(_remote(remote_dir, rel), "rb") as src, dest.open("wb") as dst:
            shutil.copyfileobj(src, dst)
    return {"layer": layer, "downloaded": len(rels), "missing": False}
