# Proton Photo Hub

> **Unofficial community project:** Proton Photo Hub is not affiliated with,
> endorsed by, or sponsored by Proton AG. Proton Drive, Proton Photos, and
> Proton are trademarks of Proton AG. This project reads your own library
> strictly read-only through Proton's published SDK.

A local-first, privacy-respecting AI hub for encrypted **Proton Drive Photos** libraries. Keeps Proton Drive as the read-only source of truth, caches thumbnails and local vector indexes on your own PC, streams full-resolution originals on demand through a bounded LRU cache, and exposes a clean `/api/v1/*` LAN API ready for Google TV and smartphone clients.

## Highlights

- **Private local AI:** EmbeddingGemma 2 semantic embeddings and InsightFace `buffalo_l` face embeddings run on your own hardware (optional real ML mode) with deterministic offline stubs for development and tests.
- **Efficient sync:** Routine 15-minute syncs are incremental and early-stop after unchanged pages; a full deletion/backdated reconciliation runs automatically every 24 hours or on demand via **Full reconcile**.
- **Smooth playback:** Cached originals are served with HTTP `Range` (`206 Partial Content`) for instant video seeking; cache misses stream into the local LRU cache.
- **Cookie-backed LAN pairing:** 6-digit single-use PIN/QR pairing sets an `HttpOnly; SameSite=Lax` cookie for paired browsers while non-browser clients use `Authorization: Bearer`. Pairing Tokens are never accepted in URL query parameters and are stored only as hashes.
- **Browsing at scale:** Paginated and filterable Events with covers, paginated Person photo views, Lightbox Prev/Next/Esc and touch swipe navigation, and server-backed media paging.
- **Multi-prototype faces:** Up to `HUB_FACE_MAX_PROTOTYPES` diverse prototypes per Person with distinct-Person ambiguity margin checks, plus on-demand **Re-match faces** for existing libraries.
- **Video thumbnail semantic search:** Video preview thumbnails are embedded for semantic search without bumping `HUB_INDEX_MODEL_VERSION`, while videos stay excluded from face detection and OCR.
- **Search UX:** Clickable Timeline Tag filter chips, `from:YYYY-MM-DD` / `to:YYYY-MM-DD` date syntax, and inline 1-click **Save as Smart Collection**.
- **OCR paused by default:** Optional local RapidOCR indexing is opt-in (`HUB_OCR_ENABLED=false` by default).

## Architecture & Docs

- **Domain Glossary**: [`CONTEXT.md`](CONTEXT.md)
- **Agent Guide**: [`AGENTS.md`](AGENTS.md)
- **ADRs**:
  - [`0001-proton-native-thumbnails-first-local-hub.md`](docs/adr/0001-proton-native-thumbnails-first-local-hub.md)
  - [`0002-python-core-with-isolated-ts-proton-sidecar.md`](docs/adr/0002-python-core-with-isolated-ts-proton-sidecar.md)
- **Research**: [`docs/research/2026-12-20-proton-photos-local-ai.md`](docs/research/2026-12-20-proton-photos-local-ai.md)
- **Deployment Guide**: [`docs/deployment.md`](docs/deployment.md) — native `systemd --user`, Tailscale WireGuard/LAN access, Docker Compose CPU/GPU, backups, and hardening
- **Governance & Legal**: [`LICENSE`](LICENSE) (Apache-2.0), [`NOTICE`](NOTICE), [`SECURITY.md`](SECURITY.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), [`CHANGELOG.md`](CHANGELOG.md)

### Monorepo Layout

- `services/hub/` — Python 3.12 (`uv`) FastAPI core, single-writer SQLite WAL + `sqlite-vec` (768d semantic + 512d biometric face embeddings), ML pipeline, search/grouping services, sidecar supervisor, and `proton-photo-hub` CLI launcher.
- `services/proton-connector/` — Isolated Node 24 / TypeScript loopback sidecar wrapping `@protontech/drive-sdk` and `@protontech/crypto` read-only (`x-pm-appversion: external-drive-protonphotohub@0.1.0`), protected by a per-launch `X-Connector-Secret` and backed by the OS keyring with an AES-256-GCM encrypted-file fallback.
- `web/` — Vite + React + TypeScript PC web interface (Timeline + Hybrid Smart Search, Tag chips, Save as Smart Collection, interactive Lightbox face tagging, People + Quick Label onboarding + Re-match faces, Collections/Smart Collections, Events, Settings & LAN Pairing).

## Prerequisites

- **Python 3.12** and **[`uv`](https://docs.astral.sh/uv/)**
- **Node.js 24+** and **npm**
- **Linux Proton keyring support** (recommended): `libsecret` (`secret-tool`) for storing Proton browser/2FA session tokens without plaintext passwords (macOS uses Keychain via `security`). Headless Linux/WSL2 automatically falls back to an AES-256-GCM encrypted file under the data directory.
- **Optional:** NVIDIA GPU with CUDA for faster real ML indexing (CPU works too).

## Quickstart (Offline Local-Folder Mode)

No Proton credentials or GPU required:

```bash
# 1. Install dependencies & build web UI + connector sidecar
uv sync --directory services/hub --python 3.12
npm --prefix services/proton-connector ci
npm --prefix services/proton-connector run build
npm --prefix web ci
npm --prefix web run build

# 2. Launch against a local directory of photos/videos with stub ML
uv run --project services/hub proton-photo-hub serve \
  --source local_folder \
  --local-folder ./sample-photos \
  --ml-backend stub
```

Open `http://127.0.0.1:8787`, navigate to **Settings → Sync now**, then browse **Timeline**, **People → Quick Label**, **Collections**, and **Events**.

## Live Proton & Real Local AI Mode

1. Install optional ML dependencies (auto-selects CUDA if available, otherwise CPU):
   ```bash
   uv sync --directory services/hub --python 3.12 --extra ml
   ```
   On first real indexing run this downloads **EmbeddingGemma 2** (`440M` text + vision, `audio_config=None`, 768-dim) and **InsightFace `buffalo_l`** (RetinaFace + ArcFace 512-dim) onto your machine. Set `HUB_ML_DEVICE=cpu` to force CPU or `HUB_ML_DEVICE=cuda` to require CUDA.
2. Configure `.env` from [`.env.example`](.env.example):
   ```bash
   cp .env.example .env
   # Set HUB_SOURCE_MODE=proton, HUB_ML_BACKEND=real, and HUB_ML_DEVICE=auto
   ```
   `.env.example` documents every `HubSettings` option, including sync reconciliation, OCR, face prototypes, and video thumbnail indexing.
3. Launch the hub with one command (runs from repo root so `.env` and relative paths resolve cleanly, and automatically spawns and supervises the TypeScript Proton Connector sidecar on `Ctrl+C` / `SIGTERM`):
   ```bash
   uv run --project services/hub proton-photo-hub serve
   ```
4. Complete Proton sign-in (with 2FA) from **Settings → Sign in with Proton**; session material is stored in the OS keyring or the encrypted-file fallback. If a real ML download is required, make sure you accept the upstream model terms below.

### Third-Party Model Weight Terms

This repository does **not** bundle ML weights. Optional real ML mode downloads them at runtime onto your own machine, where they remain subject to their own upstream terms (see [`NOTICE`](NOTICE) for details):

- **EmbeddingGemma 2** (`google/embeddinggemma-2`) — governed by the Gemma Terms of Use.
- **InsightFace `buffalo_l`** — non-commercial research model weights; not licensed for commercial use or redistribution.
- **RapidOCR / PaddleOCR** — Apache-2.0 tooling and PP-OCR models; OCR is disabled by default.

Review those upstream terms before enabling `HUB_ML_BACKEND=real` or `HUB_OCR_ENABLED=true`.

## LAN Device Pairing (Google TV & Smartphone Ready)

- Host PC loopback requests (`127.0.0.1` / `::1`) work without login. Loopback detection uses only the direct socket peer; spoofed `X-Forwarded-For` / `Forwarded` headers are ignored, and loopback `Host`/`Origin`/`Sec-Fetch-Site` headers are validated against DNS-rebinding and cross-site access.
- To accept paired devices on your trusted LAN or tailnet, bind with `--host 0.0.0.0` (or `HUB_HOST=0.0.0.0`) firewalled to `lo` and your trusted interface (such as `tailscale0`), or bind directly to your Tailscale IP. See [`docs/deployment.md`](docs/deployment.md) for why naive localhost proxying (e.g. `tailscale serve` to `127.0.0.1:8787`) conflicts with loopback/CSRF guards and what an HTTPS reverse proxy must configure.
- Generate a short-lived 6-digit single-use PIN and QR payload (default TTL 300 seconds) in **Settings → Generate pairing PIN**.
- Clients exchange the PIN via `POST /api/v1/pairing/exchange` with `{ "pin": "123456", "device_name": "Living Room TV" }`:
  - **Paired browsers:** the exchange sets an `HttpOnly; SameSite=Lax; Path=/` cookie (`pph_pairing_token`, with `Secure` set over HTTPS) and the web UI never stores the token in `localStorage` or URLs. Cookie-authenticated `POST`/`PATCH`/`DELETE` requests are protected by `Origin` and `Sec-Fetch-Site` CSRF checks.
  - **Non-browser API clients:** send `Authorization: Bearer <token>` using the `token` returned in the JSON exchange response. Pairing Tokens are never accepted in URL query parameters.
- Check session state with `GET /api/v1/pairing/session`; **Unpair** (or `POST /api/v1/pairing/logout`) clears the cookie and revokes that device immediately.
- Revoke any device at any time in **Settings → Paired Devices → Revoke** (loopback-only admin API). PIN exchange is rate-limited per client IP and globally.

## Deployment

Pre-built deployment recipes live in [`docs/deployment.md`](docs/deployment.md):

- Native Linux/WSL2 with `systemd --user` (and `loginctl enable-linger`) plus WSL2 CUDA notes and keyring/encrypted-file session storage.
- Tailscale WireGuard/LAN binding (plus HTTPS reverse proxy requirements) and the pairing walkthrough for phones and TVs.
- Docker Compose (CPU default, optional NVIDIA GPU build via `INSTALL_ML=true`) with headless encrypted session storage and SQLite backup/restore.
- Security hardening checklist — never expose raw port `8787` to the public internet.

## Verification Commands

```bash
uv run --directory services/hub ruff check src tests
uv run --directory services/hub pytest
npm --prefix services/proton-connector run typecheck
npm --prefix services/proton-connector test
npm --prefix web test
npm --prefix web run build
```

## Privacy Notes

- Zero telemetry: no images, embeddings, biometric vectors, metadata, or search queries leave your machine.
- Proton Drive is accessed **read-only**; Collections, Smart Collections, Events, Person labels, and Pairing Token hashes live solely in your local `data/` directory (gitignored).
- Pairing Tokens are stored only as SHA-256 hashes and can be revoked immediately. Keep `data/`, `.env`, and session files private and use full-disk encryption.

## License & Contributing

Proton Photo Hub is released under the [Apache License 2.0](LICENSE). See [`NOTICE`](NOTICE) for the unofficial-project disclaimer and third-party notices, [`CONTRIBUTING.md`](CONTRIBUTING.md) for offline development and verification steps, [`SECURITY.md`](SECURITY.md) for private vulnerability reporting and the local threat model, and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) for community expectations.
