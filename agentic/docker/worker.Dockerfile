# syntax=docker/dockerfile:1
# Plan sections 10 and 12. Build with the repository root as the context.
FROM ghcr.io/astral-sh/uv:0.12.19 AS uv
FROM python:3.14-slim AS build

COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/avk-venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy
WORKDIR /opt/avk-source

# The locked, non-editable path dependency builds the engine wheel from this checkout.
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src/ src/
COPY agentic/pyproject.toml agentic/uv.lock agentic/README.md agentic/.python-version agentic/
COPY agentic/src/ agentic/src/
COPY agentic/demo/ agentic/demo/
# Optional extras, space-separated, e.g. `postgres` (compose.postgres.yaml) or
# `postgres objectstore` (with compose.objectstore.yaml; plan section 12).
ARG AVK_EXTRAS=""
RUN --mount=type=cache,target=/root/.cache/uv     uv sync --project agentic --locked --no-dev $(for extra in $AVK_EXTRAS; do printf -- '--extra %s ' "$extra"; done)

FROM python:3.14-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 avk \
    && useradd --uid 10001 --gid 10001 --create-home avk \
    && install -d -o avk -g avk -m 0700 /var/lib/avk-agents /var/cache/avk \
    && git config --system --add safe.directory /repo

COPY --from=build /usr/local/bin/uv /usr/local/bin/uv
COPY --from=build /opt/avk-venv/ /opt/avk-venv/
# The service verifies engine provenance by rebuilding its wheel on first use.
# The agent sources also supply the console and the demo governance records.
COPY --from=build /opt/avk-source/ /opt/avk-source/

ENV HOME=/home/avk \
    PATH="/opt/avk-venv/bin:${PATH}" \
    VIRTUAL_ENV=/opt/avk-venv \
    UV_OFFLINE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FASTMCP_CHECK_FOR_UPDATES=off \
    AVK_AGENTS_HOME=/var/lib/avk-agents \
    AVK_AGENTS_REPO=/opt/avk-source \
    AVK_AGENTS_MODEL_PROVIDER=offline \
    AVK_CACHE_DIR=/var/cache/avk \
    NUMBA_CACHE_DIR=/var/cache/avk/numba \
    AVK_AGENTS_ENGINE_LOCK=/var/cache/avk/engine.lock

WORKDIR /opt/avk-source/agentic
USER 10001:10001
EXPOSE 8770
ENTRYPOINT ["/bin/sh", "-c", "umask 077; exec \"$@\"", "avk"]
CMD ["avk-agents", "serve", "--host", "0.0.0.0", "--port", "8770"]
