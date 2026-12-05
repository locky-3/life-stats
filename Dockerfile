#
# Statquest: one image, one port. The SPA is built in a node stage and served by FastAPI.
# Works with the classic builder as well as BuildKit (no cache mounts on purpose).
#   docker compose up --build        -> http://localhost:8080 (demo mode without .env)
#
# Layout inside the image (the paths matter, see notes below):
#   /app/.venv               Python virtualenv (uv, locked, no dev deps)
#   /app/backend/statquest   the package (installed editable, so ...)
#   /app/backend/dbt         ... the engine finds its dbt project next to it (engine/dbt_runner.py)
#   /app/config/rules.yaml   shipped default rules, copied to /data/rules.yaml on first start
#   /app/static              built SPA
#   /data                    volume: DuckDB file, user rules, temp uploads

ARG NODE_IMAGE=node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af

# --- uv binary ------------------------------------------------------------------
FROM ${UV_IMAGE} AS uv

# --- 1. frontend ----------------------------------------------------------------
FROM ${NODE_IMAGE} AS frontend
WORKDIR /src/frontend
ENV CI=1 NPM_CONFIG_UPDATE_NOTIFIER=false NPM_CONFIG_FUND=false NPM_CONFIG_AUDIT=false
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# The type contract lives in frontend/src/api/types.ts and is part of the copy above.
RUN npm run build

# --- 2. backend dependencies ----------------------------------------------------
FROM ${PYTHON_IMAGE} AS backend
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.12 \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app/backend
# Dependencies first (cached layer), then the project itself.
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY backend/statquest ./statquest
COPY backend/dbt ./dbt
# Editable install (uv's default): the .pth points at /app/backend, so
# `statquest/engine/dbt_runner.py` resolves `parents[2] / "dbt"` to /app/backend/dbt.
# The dbt project uses no packages, so there is no `dbt deps` step to pre-compile.
RUN uv sync --locked --no-dev --no-cache \
 && rm -rf dbt/target dbt/logs dbt/dbt_packages \
 && /app/.venv/bin/python -c "import statquest.main, dbt.cli.main"

# --- 3. runtime -----------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="Statquest" \
      org.opencontainers.image.description="Your real life as an RPG character sheet. Self-hosted, local-first." \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/locky-3/life-stats"

RUN groupadd --system --gid 10001 statquest \
 && useradd --system --uid 10001 --gid statquest --home-dir /home/statquest --create-home \
        --shell /usr/sbin/nologin statquest \
 && mkdir -p /data \
 && chown statquest:statquest /data

COPY --from=backend /app/.venv /app/.venv
COPY --from=backend /app/backend /app/backend
COPY config/ /app/config/
COPY --from=frontend /src/frontend/dist /app/static

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DO_NOT_TRACK=1 \
    DBT_SEND_ANONYMOUS_USAGE_STATS=false \
    STATQUEST_HOST=0.0.0.0 \
    STATQUEST_PORT=8080 \
    STATQUEST_DATA_DIR=/data \
    STATQUEST_STATIC_DIR=/app/static \
    STATQUEST_DEFAULT_RULES_PATH=/app/config/rules.yaml

WORKDIR /app
USER statquest:statquest
VOLUME ["/data"]
EXPOSE 8080

# The first start backfills 90 days of demo data and runs dbt once, so allow a generous start period.
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD ["python", "-c", "import os, sys, urllib.request; port = os.environ.get('STATQUEST_PORT', '8080'); sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{port}/api/v1/health', timeout=4).status == 200 else 1)"]

CMD ["statquest"]
