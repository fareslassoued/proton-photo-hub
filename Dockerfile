# syntax=docker/dockerfile:1

# ---------- Web UI build ----------
FROM node:24-bookworm-slim AS web-builder
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ---------- Proton Connector sidecar build ----------
FROM node:24-bookworm-slim AS connector-builder
WORKDIR /app/services/proton-connector
COPY services/proton-connector/package.json services/proton-connector/package-lock.json ./
RUN npm ci
COPY services/proton-connector/tsconfig.json ./
COPY services/proton-connector/src ./src
COPY services/proton-connector/test ./test
RUN npm run build && npm prune --omit=dev

# ---------- Runtime ----------
FROM python:3.12-slim-bookworm AS runtime

ARG INSTALL_ML=false

# uv binary, Node 24 binary (ConnectorSupervisor spawns `node`), and minimal system libs.
COPY --from=ghcr.io/astral-sh/uv:0.10 /uv /uvx /bin/
COPY --from=node:24-bookworm-slim /usr/local/bin/node /usr/local/bin/node

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libstdc++6 libatomic1 \
    && if [ "$INSTALL_ML" = "true" ]; then \
         apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1; \
       fi \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Hub Python environment (frozen lockfile; optionally with ML extras).
COPY services/hub/pyproject.toml services/hub/uv.lock services/hub/
COPY services/hub/src services/hub/src
ENV UV_PYTHON_DOWNLOADS=never
RUN if [ "$INSTALL_ML" = "true" ]; then \
      uv sync --directory services/hub --python 3.12 --frozen --no-dev --no-cache --extra ml; \
    else \
      uv sync --directory services/hub --python 3.12 --frozen --no-dev --no-cache; \
    fi

# Built web UI and connector sidecar (package.json + production node_modules + dist).
COPY --from=web-builder /app/web/dist /app/web/dist
COPY --from=connector-builder /app/services/proton-connector/package.json /app/services/proton-connector/package.json
COPY --from=connector-builder /app/services/proton-connector/dist /app/services/proton-connector/dist
COPY --from=connector-builder /app/services/proton-connector/node_modules /app/services/proton-connector/node_modules

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin app \
    && mkdir -p /data /home/app/.cache /home/app/.insightface \
    && chown -R app:app /app /data /home/app/.cache /home/app/.insightface

ENV HUB_HOST=0.0.0.0 \
    HUB_DATA_DIR=/data \
    HOME=/home/app \
    UV_CACHE_DIR=/home/app/.cache/uv \
    PYTHONUNBUFFERED=1

EXPOSE 8787
USER app

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/v1/health', timeout=4).read()"]

CMD ["uv", "run", "--directory", "/app/services/hub", "--no-sync", "proton-photo-hub", "serve", "--web-dist", "/app/web/dist", "--connector-dir", "/app/services/proton-connector"]
