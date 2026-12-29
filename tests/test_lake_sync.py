"""Phase 5.2: the lake persists in Azure (ADR-014). Gold, Silver and the review index are pushed to
ADLS after a successful run and the index is pulled back before the next one, so it is reused
instead of rebuilt. Tests use fsspec's in-memory filesystem as a stand-in for ADLS: no cloud in CI.
"""

from __future__ import annotations

import uuid

import fsspec
import pytest
import yaml

from kaizen.cloud import LAYERS, adls_fs, pull, push

ROOT_DIR = __import__("pathlib").Path(__file__).resolve().parents[1]


@pytest.fixture
def lake(tmp_path):
    gold = tmp_path / "data" / "03_processed"
    (gold / "review_index" / "review_chunks.lance").mkdir(parents=True)
    (gold / "dim_product.parquet").write_bytes(b"gold-dim")
    (gold / "fact_review.parquet").write_bytes(b"gold-fact")
    (gold / "review_index" / "manifest.json").write_text('{"fingerprint": "abc"}')
    (gold / "review_index" / "review_chunks.lance" / "data.bin").write_bytes(b"vectors")
    silver = tmp_path / "data" / "02_interim"
    silver.mkdir(parents=True)
    (silver / "reviews.parquet").write_bytes(b"silver")
    return tmp_path / "data"


@pytest.fixture
def remote():
    fs = fsspec.filesystem("memory")
    root = f"/kaizen-{uuid.uuid4().hex[:8]}"          # memory fs is shared: one root per test
    for c in ("bronze", "silver", "gold"):
        fs.mkdir(f"{root}/{c}")
    return fs, root


def test_push_uploads_then_skips_unchanged(lake, remote):
    fs, root = remote
    first = push(lake, "gold", fs, root=root)
    assert first["uploaded"] == 2 and first["skipped"] == 0
    assert fs.cat(f"{root}/gold/dim_product.parquet") == b"gold-dim"
    assert not fs.exists(f"{root}/gold/review_index/manifest.json")        # gold excludes the index
    again = push(lake, "gold", fs, root=root)
    assert again["uploaded"] == 0 and again["skipped"] == 2                 # nothing changed, nothing sent
    (lake / "03_processed" / "fact_review.parquet").write_bytes(b"gold-fact-v2")
    changed = push(lake, "gold", fs, root=root)
    assert changed["uploaded"] == 1 and fs.cat(f"{root}/gold/fact_review.parquet") == b"gold-fact-v2"


def test_index_round_trip_restores_identical_files(lake, remote, tmp_path):
    fs, root = remote
    push(lake, "index", fs, root=root)
    assert fs.exists(f"{root}/gold/review_index/review_chunks.lance/data.bin")
    fresh = tmp_path / "fresh" / "data"
    got = pull(fresh, "index", fs, root=root)
    assert got["downloaded"] == 2 and not got["missing"]
    restored = fresh / "03_processed" / "review_index"
    assert (restored / "manifest.json").read_text() == '{"fingerprint": "abc"}'
    assert (restored / "review_chunks.lance" / "data.bin").read_bytes() == b"vectors"


def test_pull_from_an_empty_lake_is_not_an_error(remote, tmp_path):
    fs, root = remote
    got = pull(tmp_path / "data", "index", fs, root=root)
    assert got == {"layer": "index", "downloaded": 0, "missing": True}


def test_layers_map_to_the_bicep_containers():
    assert set(LAYERS) == {"silver", "gold", "index", "registry", "quarantine"}   # last two: INV-02 (5.5)
    assert {spec["container"] for spec in LAYERS.values()} <= {"bronze", "silver", "gold"}


def test_adls_signs_in_keylessly(monkeypatch):
    seen = {}

    class FakeFS:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr("adlfs.AzureBlobFileSystem", FakeFS)
    adls_fs("stkaizenabc")
    assert seen["account_name"] == "stkaizenabc"
    assert type(seen["credential"]).__name__ == "DefaultAzureCredential"      # CLI login or managed identity
    assert not any(seen.get(k) for k in ("account_key", "connection_string", "sas_token", "client_secret"))


def test_cli_skips_cleanly_without_azure(monkeypatch, tmp_path, capsys):
    import importlib.util

    monkeypatch.delenv("AZURE_STORAGE_ACCOUNT", raising=False)
    spec = importlib.util.spec_from_file_location("ls", ROOT_DIR / "scripts" / "lake_sync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["push", "--layer", "gold", "--lake", str(tmp_path)]) == {"skipped": "no Azure lake configured"}


def test_pipeline_pulls_index_before_building_and_pushes_only_after_success():
    wf = yaml.safe_load((ROOT_DIR / ".github/workflows/pipeline.yml").read_text())
    job = wf["jobs"]["pipeline"]
    assert job["permissions"]["id-token"] == "write"
    names = [s.get("name", "") for s in job["steps"]]
    runs = [s.get("run", "") for s in job["steps"]]
    pull_at = next(i for i, r in enumerate(runs) if "lake_sync.py pull" in r)
    build_at = next(i for i, r in enumerate(runs) if "build_review_index.py" in r)
    push_at = next(i for i, r in enumerate(runs) if "lake_sync.py push" in r)
    assert pull_at < build_at < push_at
    push_step = job["steps"][push_at]
    assert "success()" in push_step["if"] and "AZURE_STORAGE_ACCOUNT" in push_step["if"]
    login = next(s for s in job["steps"] if "azure/login" in s.get("uses", ""))
    assert "vars.AZURE_CLIENT_ID" in login["if"] and any("lake" in n.lower() for n in names)
    cache = next(s for s in job["steps"] if "cache/restore" in s.get("uses", "") and "review_index" in str(s))
    assert "steps.lake_index.outputs.missing != 'false'" in cache["if"]        # Azure first, cache as fallback
    pull_step = job["steps"][pull_at]
    assert pull_step["id"] == "lake_index" and pull_step["continue-on-error"] is True


def test_pull_reports_missing_to_the_workflow(remote, tmp_path, monkeypatch):
    import importlib.util

    out_file = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out_file))
    monkeypatch.setenv("AZURE_STORAGE_ACCOUNT", "fake")
    fs, root = remote
    spec = importlib.util.spec_from_file_location("ls2", ROOT_DIR / "scripts" / "lake_sync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "adls_fs", lambda account: fs)
    monkeypatch.setattr(mod, "pull", lambda lake, layer, f: __import__("kaizen.cloud", fromlist=["pull"]).pull(lake, layer, f, root=root))
    mod.main(["pull", "--layer", "index", "--lake", str(tmp_path / "data")])
    assert out_file.read_text() == "missing=true\n"
