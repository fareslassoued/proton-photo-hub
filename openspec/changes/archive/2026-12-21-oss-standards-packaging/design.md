# Design: Open-Source Standards & Deployment Packaging

## Context

Milestone 3 (`oss-standards-packaging`) brings the repository to high open-source standards (`v0.1.0`) with full deployment packaging while remaining strictly disjoint from Milestone 2 (`intelligence-search-ux`). **Strict boundary**: MUST NOT edit any file under `services/` or `web/`.

## File Manifest & Constraints

1. **`LICENSE`**: Verbatim Apache License 2.0 text (`Copyright 2026 Proton Photo Hub Contributors`).
2. **`NOTICE`**:
   - Unofficial-project disclaimer: not affiliated with, endorsed by, or sponsored by Proton AG.
   - Third-party runtime ML model weight notices: EmbeddingGemma 2 (Gemma Terms of Use), InsightFace `buffalo_l` (non-commercial research model weights notice), RapidOCR (Apache-2.0 / PaddleOCR).
   - Runtime SDK acknowledgment: `@protontech/drive-sdk` and `@protontech/crypto`.
3. **`SECURITY.md`**: Supported version (`0.1.x`), private vulnerability reporting (GitHub Security Advisories), local threat model (loopback-only admin routes, `HttpOnly; SameSite=Lax` cookie + CSRF checks, read-only Proton access, OS keyring / AES-256-GCM encrypted-file fallback in `CONNECTOR_DATA_DIR`, zero telemetry).
4. **`CONTRIBUTING.md`**: Python 3.12 (`uv`) + Node 24 setup, offline `local_folder` + `stub` ML workflow, OpenSpec + `CONTEXT.md` + `AGENTS.md` + ADRs pointers, exact verification commands, strict privacy rule (zero personal filenames, real names, tokens, or emails in tests/issues/PRs).
5. **`CODE_OF_CONDUCT.md`**: Contributor Covenant v2.1.
6. **`CHANGELOG.md`**: Keep a Changelog format with `[Unreleased]` and `[0.1.0]` summarizing core platform, Milestone 1 (incremental sync + 24h reconcile, HTTP `Range` `206` cache hits, `HttpOnly` cookie LAN auth removing `?token=`, paginated Events/Person photos, Lightbox nav, OCR paused by default), and Milestone 2 (multi-prototype faces + re-match, video thumbnail semantic search, Timeline tag chips + `from:`/`to:` + 1-click Save as Smart Collection).
7. **`.github/workflows/ci.yml`**:
   - Triggers: `push` (`main`) and `pull_request`.
   - `concurrency` with `cancel-in-progress: true`.
   - Three parallel `ubuntu-latest` jobs:
     - `hub`: `astral-sh/setup-uv`, Python 3.12, `uv sync --directory services/hub --python 3.12 --frozen`, `uv run --directory services/hub ruff check src tests`, `uv run --directory services/hub pytest`.
     - `proton-connector`: `actions/setup-node` (Node 24), `npm ci` in `services/proton-connector`, `npm run typecheck`, `npm test`.
     - `web`: `actions/setup-node` (Node 24), `npm ci` in `web`, `npm test`, `npm run build`.
8. **`.github/ISSUE_TEMPLATE/bug_report.yml`**, **`feature_request.yml`**, **`config.yml`**: Structured GitHub issue forms (with privacy reminder never to attach real tokens, session files, emails, or personal media).
9. **`.github/PULL_REQUEST_TEMPLATE.md`**: Concise checklist covering verification commands, OpenSpec/doc alignment, privacy sweep, and scoped diff.
10. **`.env.example`**: Complete documented template covering every `HubSettings` field (including Milestone 1 & 2 keys):
    - `HUB_DATA_DIR=data`
    - `HUB_CACHE_MAX_BYTES=2147483648`
    - `HUB_SYNC_INTERVAL_MINUTES=15`
    - `HUB_SYNC_RECONCILE_INTERVAL_HOURS=24`
    - `HUB_SOURCE_MODE=local_folder`
    - `HUB_LOCAL_FOLDER_PATH=./sample-photos`
    - `# HUB_CONNECTOR_URL=http://127.0.0.1:8788`
    - `# HUB_CONNECTOR_SECRET=`
    - `HUB_ML_BACKEND=stub`
    - `HUB_ML_DEVICE=auto`
    - `HUB_INDEX_MODEL_VERSION=embeddinggemma2-440m+buffalo_l`
    - `HUB_INDEX_VIDEO_THUMBNAILS=true`
    - `HUB_OCR_ENABLED=false`
    - `HUB_OCR_MIN_CONFIDENCE=0.5`
    - `HUB_OCR_MIN_EMBED_CHARS=12`
    - `HUB_SEMANTIC_DIM=768`
    - `HUB_FACE_DIM=512`
    - `HUB_FACE_MATCH_THRESHOLD=0.62`
    - `HUB_FACE_MATCH_MARGIN=0.05`
    - `HUB_FACE_MAX_PROTOTYPES=5`
    - `HUB_FACE_MIN_CLUSTER_SIZE=3`
    - `HUB_EVENT_GAP_HOURS=12.0`
    - `HUB_EVENT_MIN_ITEMS=3`
    - `HUB_HOST=127.0.0.1`
    - `HUB_PORT=8787`
    - `HUB_PAIRING_PIN_TTL_SECONDS=300`
11. **`README.md`**: Unofficial disclaimer, architecture & feature overview (including Milestones 1 & 2), offline quickstart, live Proton + GPU setup, updated LAN pairing docs (6-digit PIN → `HttpOnly` cookie for browsers or `Authorization: Bearer` for non-browser API clients; remove stale `?token=` docs), third-party model weight notices, and links to `LICENSE`, `NOTICE`, `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CHANGELOG.md`, and `docs/deployment.md`.
12. **`Dockerfile`**: Multi-stage:
    - Builder stage (`node:24-slim`): builds `web/dist` and `services/proton-connector/dist` via `npm ci` + `npm run build` (pruning devDependencies for connector or copying runtime `node_modules`).
    - Runtime stage (`python:3.12-slim`): copies `node` binary (and required libs if needed) from `node:24-slim` and `uv` from `ghcr.io/astral-sh/uv:latest`, installs `services/hub` with `uv sync --directory services/hub --python 3.12 --frozen --no-dev` (plus `--extra ml` when `ARG INSTALL_ML=true`), runs as non-root user `app`, sets `ENV HUB_HOST=0.0.0.0 HUB_DATA_DIR=/data`, `EXPOSE 8787`, `HEALTHCHECK` hitting `http://127.0.0.1:8787/api/v1/health`, and `CMD ["uv", "run", "--directory", "/app/services/hub", "--no-sync", "proton-photo-hub", "serve", "--web-dist", "/app/web/dist", "--connector-dir", "/app/services/proton-connector"]`.
13. **`.dockerignore`**: Excludes `.git`, `services/hub/data`, `data`, `.venv`, `**/.venv`, `node_modules`, `**/node_modules`, `dist`, `**/dist`, `__pycache__`, `**/__pycache__`, `.pytest_cache`, `.ruff_cache`, `.env`, `*.sqlite*`, `sample-photos`.
14. **`compose.yaml`**: Builds `.` with `INSTALL_ML` build arg (default `false`), binds `127.0.0.1:8787:8787` by default (with commented LAN/Tailscale and NVIDIA GPU reservation examples), persists `./data:/data` and `./model-cache:/home/app/.cache`, `restart: unless-stopped`.
15. **`docs/deployment.md`**: Native Linux/WSL2 `systemd --user` service unit + `loginctl enable-linger` + WSL2 CUDA note + keyring/encrypted-file fallback, Tailscale LAN/HTTPS (`tailscale serve`) + mobile/TV pairing walkthrough, Docker Compose CPU & NVIDIA GPU + headless session storage + SQLite backup/restore (`sqlite3 .backup`), and security hardening (never expose raw port `8787` directly to the public internet).

## Verification Strategy

- Parse-validate `.github/workflows/ci.yml`, `.github/ISSUE_TEMPLATE/*.yml`, and `compose.yaml` with Python (`yaml.safe_load` or structural check if PyYAML is unavailable).
- Verify all relative Markdown links across `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, and `docs/deployment.md` resolve to existing files in the repo.
- Confirm `.env.example` documents every field declared on `HubSettings` (`services/hub/src/proton_photo_hub/config.py`).
- Confirm `git diff --name-only` contains zero files under `services/` or `web/`.
