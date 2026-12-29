# Kaizen pipeline image (Phase 5.3, ADR-014). Built and smoke-tested on every PR; pushed to Azure
# Container Registry from main. The weekly Container Apps Job (5.4) runs it.
#
# Only what the job needs goes in: no data, no secrets, no tests (see .dockerignore).
FROM python:3.12-slim-bookworm

# uv, pinned to the version the repo uses (never :latest, so builds are reproducible)
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/.cache/huggingface \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed

WORKDIR /app

# 1) Dependencies first, from the lockfile only: this layer is cached until uv.lock changes.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# 2) The code and the files it reads at run time.
COPY src ./src
COPY scripts ./scripts
COPY config ./config
COPY semantic ./semantic
COPY docs/SPEC.yaml ./docs/SPEC.yaml
RUN uv sync --frozen --no-dev

# 3) Run as an unprivileged user; it owns only the lake and cache folders.
RUN useradd --create-home --uid 10001 kaizen \
    && mkdir -p /app/data /app/.cache /app/reports \
    && chown -R kaizen:kaizen /app/data /app/.cache /app/reports
USER kaizen

ENV PATH="/app/.venv/bin:$PATH"

# Default: prove the image works. The scheduled job (5.4) passes its own command.
CMD ["python", "-c", "import kaizen, kaizen.cloud, kaizen.cloud.weekly, kaizen.rag, kaizen.agent; print('kaizen image ok')"]
