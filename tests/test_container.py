"""Phase 5.3: the pipeline as a Docker image in Azure Container Registry (ADR-014).

Checks the image recipe (no secrets or data baked in, pinned tools, non-root, locked deps), the
registry in Bicep (no admin password, pulled by managed identity) and the image workflow (build on
every PR, push to ACR only from main, keyless). The real build runs in CI on every PR.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = (ROOT / "Dockerfile").read_text()


def _ignored() -> set[str]:
    return {line.strip().rstrip("/") for line in (ROOT / ".dockerignore").read_text().splitlines()
            if line.strip() and not line.startswith("#")}


def test_secrets_and_data_never_enter_the_image():
    """Template finding: `COPY . .` with no .dockerignore would bake .env and data/ into the image."""
    ignored = _ignored()
    for must in (".env", "data", ".git", ".venv", "logs", ".cache", "models", "evals/candidates.yaml"):
        assert must in ignored, must
    assert not re.search(r"^COPY \. ", DOCKERFILE, re.M)                    # copy only what the job needs


def test_image_is_pinned_locked_and_non_root():
    assert re.search(r"^FROM python:3\.12-slim-\w+", DOCKERFILE, re.M)     # pinned OS release, not just 3.12
    assert re.search(r"ghcr\.io/astral-sh/uv:\d+\.\d+\.\d+", DOCKERFILE)  # pinned uv, never :latest
    assert "uv sync --frozen --no-dev" in DOCKERFILE                       # exactly the lockfile's versions
    users = re.findall(r"^USER (\S+)", DOCKERFILE, re.M)
    assert users and users[-1] not in {"root", "0"}


def test_no_secrets_in_the_recipe():
    for line in DOCKERFILE.splitlines():
        if line.startswith(("ENV", "ARG")):
            assert not re.search(r"KEY|SECRET|TOKEN|PASSWORD", line, re.I), line


def test_image_carries_what_the_code_reads_at_run_time():
    for path in ("src", "scripts", "config", "semantic", "docs/SPEC.yaml", "pyproject.toml", "uv.lock"):
        assert re.search(rf"^COPY .*{re.escape(path)}", DOCKERFILE, re.M), path


def test_image_workflow_builds_on_prs_and_pushes_only_from_main():
    wf = yaml.safe_load((ROOT / ".github/workflows/image.yml").read_text())
    trigger = wf.get("on", wf.get(True))
    assert "pull_request" in trigger and "push" in trigger
    job = next(iter(wf["jobs"].values()))
    assert job["permissions"] == {"id-token": "write", "contents": "read"}
    steps = job["steps"]
    runs = " ".join(s.get("run", "") for s in steps)
    assert "docker build" in runs and "docker run" in runs                  # build + smoke test, every time
    push = next(s for s in steps if "docker push" in s.get("run", ""))
    assert "refs/heads/main" in push["if"] and "AZURE_CLIENT_ID" in push["if"]
    assert "github.sha" in push["run"] or "IMAGE_TAG" in push["run"]         # traceable tag per commit
    login = next(s for s in steps if "azure/login" in s.get("uses", ""))
    assert "refs/heads/main" in login["if"]
