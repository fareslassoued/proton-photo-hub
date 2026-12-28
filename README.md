<div align="center">

# Proton Photo Hub

**A local-first, privacy-respecting AI hub for encrypted Proton Drive Photos libraries.**

Read-only Proton Drive sync, local semantic & face search on your own hardware, cached `Range`-streamed playback, and a cookie-paired LAN API for phones, browsers, and Google TV.

[![CI](https://github.com/fareslassoued/proton-photo-hub/actions/workflows/ci.yml/badge.svg)](https://github.com/fareslassoued/proton-photo-hub/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Node.js 24](https://img.shields.io/badge/Node.js-24-339933?logo=node.js&logoColor=white)
![Privacy: Zero Telemetry](https://img.shields.io/badge/Privacy-Zero%20Telemetry%20%C2%B7%20Read--Only%20Proton-6D28D9)

[Why Proton Photo Hub](#why-proton-photo-hub) · [UI Tour](#tour-of-the-web-ui) · [How It Works](#how-it-works) · [Quickstart](#quickstart-offline-local-folder-mode) · [Live Proton & AI](#live-proton--real-local-ai-mode) · [LAN Pairing](#lan-device-pairing-google-tv--smartphone-ready) · [Deployment](#deployment)

<br />

<img src="docs/assets/demo-walkthrough.gif" alt="Proton Photo Hub walkthrough: Timeline search, Save as Smart Collection, Lightbox face boxes, People & Quick Label, Events, and LAN Pairing" width="900" />

<sub><i>All screenshots and the walkthrough GIF use 100% synthetic demo photos and fictional names — zero real user media.</i></sub>

</div>

> [!NOTE]
> **Unofficial community project:** Proton Photo Hub is not affiliated with, endorsed by, or sponsored by Proton AG. Proton Drive, Proton Photos, and Proton are trademarks of Proton AG. This project reads your own library **strictly read-only** through Proton's published SDK.

## Why Proton Photo Hub?

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Private Local AI</h3>
      <p><b>EmbeddingGemma 2</b> (768d text + vision) and <b>InsightFace <code>buffalo_l</code></b> (512d faces, including video preview thumbnails) run on your own CPU or CUDA GPU with batched indexing — zero cloud inference, plus deterministic offline stubs for dev and tests.</p>
    </td>
    <td width="50%" valign="top">
      <h3>Isolated Read-Only Sidecar</h3>
      <p>A dedicated Node 24 TypeScript sidecar wraps <code>@protontech/drive-sdk</code> read-only behind a per-launch <code>X-Connector-Secret</code>, storing sessions in your OS keyring (or AES-256-GCM fallback).</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Thumbnails-First &amp; Fast Playback</h3>
      <p>15-minute incremental syncs early-stop on unchanged pages (with 24h or on-demand <b>Full reconcile</b>). Originals stream on demand into a bounded LRU cache served with HTTP <code>206 Partial Content</code>.</p>
    </td>
    <td width="50%" valign="top">
      <h3>Hybrid Search, Places &amp; Smart Collections</h3>
      <p>Combine natural language, People, clickable Tag &amp; offline GPS Place chips (<code>City, Country</code>), video thumbnail search, <code>from:</code>/<code>to:</code> dates, and recurring rules (<i>weekends</i>, <i>16th of every month</i>) — then 1-click <b>Save as Smart Collection</b>.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Multi-Prototype Faces &amp; Cluster Inspector</h3>
      <p>Up to <code>HUB_FACE_MAX_PROTOTYPES</code> diverse prototypes per Person with distinct-Person margin checks, interactive Lightbox face boxes, <b>Quick Label</b> onboarding, aliases, splits, merges, <b>Re-match faces</b>, and per-cluster face inspection/cherry-picking.</p>
    </td>
    <td width="50%" valign="top">
      <h3>Secure LAN &amp; Tailnet Pairing</h3>
      <p>6-digit single-use PIN/QR pairing issues an <code>HttpOnly; SameSite=Lax</code> cookie for browsers (or <code>Authorization: Bearer</code> for API clients) with CSRF checks, no query tokens, and instant revoke. Installable smartphone PWA with SVG QR pairing and HTTPS via <code>HUB_PUBLIC_URL</code> + <code>tailscale serve</code>.</p>
    </td>
  </tr>
</table>

<sub>Optional local RapidOCR document indexing is built in and <b>paused by default</b> (<code>HUB_OCR_ENABLED=false</code>).</sub>

## Tour of the Web UI

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/ui-timeline-search.png" alt="Timeline hybrid natural-language search with parsed chips and Save as Smart Collection" width="100%" /><br />
      <b>Timeline &amp; Hybrid Search</b><br />
      <sub>Natural-language parsing (<code>Elena beach 2025</code>), People/Tag/Place chips, sticky month headers, Year quick-jump, infinite scroll, "On This Day" Memories, and inline <b>Save as Smart Collection</b>.</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/ui-lightbox-faces.png" alt="Lightbox viewer showing full-resolution status bar and interactive gold face detection boxes" width="100%" /><br />
      <b>Lightbox &amp; Face Tagging</b><br />
      <sub>On-demand full-resolution status bar, prefetched Prev/Next navigation, <b>Download original</b>, Place badge, face-box toggle, <b>Find similar</b>, and clickable face boxes for tagging or splitting.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/ui-people.png" alt="People and Face Onboarding view with named people, aliases, Re-match faces, Quick Label, and unnamed clusters" width="100%" /><br />
      <b>People &amp; Quick Label</b><br />
      <sub>Multi-prototype People cards with aliases, <b>Re-match faces</b>, and a cluster face inspector to cherry-pick <b>Split / Assign / Ignore</b> inside mixed unnamed clusters.</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/ui-events.png" alt="Events page showing auto-grouped trips with 16:9 cover thumbnails and date spans" width="100%" /><br />
      <b>Auto-Grouped Events</b><br />
      <sub>Paginated, year- and title-filterable Events with 16:9 cover thumbnails, editable custom titles, and date ranges.</sub>
    </td>
  </tr>
</table>

<details>
  <summary><b>Settings, Sync &amp; 6-Digit LAN Pairing</b></summary>
  <br />
  <div align="center">
    <img src="docs/assets/ui-settings-pairing.png" alt="Settings page showing sync status, LRU cache, paired device, 6-digit pairing PIN with countdown, and QR payload" width="900" />
  </div>
  <p align="center"><sub>Host-PC admin console (loopback-only): Proton sign-in, incremental sync &amp; full reconcile, offline Places backfill, pending video-face indexing, original media LRU cache, OCR status, and short-lived 6-digit PIN + QR payload with live expiry countdown.</sub></p>
</details>

## How It Works

```mermaid
flowchart LR
  proton["Proton Drive Photos<br/>(Encrypted, Read-Only)"]
  sidecar["Proton Connector Sidecar<br/>(Node 24 / TypeScript)<br/>X-Connector-Secret + Keyring"]
  subgraph hub["Proton Photo Hub Core (Python 3.12 / FastAPI)"]
    sync["Incremental Sync &amp;<br/>24h Full Reconcile"]
    ml["Local AI Pipeline<br/>EmbeddingGemma 2 + buffalo_l"]
    db[("SQLite WAL + sqlite-vec<br/>768d Scene / 512d Faces")]
    cache[("Bounded LRU Cache<br/>Thumbnails + Originals")]
  end
  host["Host PC Web UI<br/>(Loopback Admin)"]
  lan["Paired LAN / Tailnet Devices<br/>(Phones, Browsers, Google TV)"]

  proton -- "HTTPS (read-only SDK)" --> sidecar
  sidecar -- "Loopback IPC" --> sync
  sync --> ml
  ml --> db
  sync --> cache
  db --> host
  cache -- "HTTP Range 206" --> host
  db --> lan
  cache -- "Cookie / Bearer" --> lan
```

### Monorepo Layout

- `services/hub/` — Python 3.12 (`uv`) FastAPI core, single-writer SQLite WAL + `sqlite-vec` (768d semantic + 512d biometric face embeddings), ML pipeline, search/grouping services, sidecar supervisor, and `proton-photo-hub` CLI launcher.
- `services/proton-connector/` — Isolated Node 24 / TypeScript loopback sidecar wrapping `@protontech/drive-sdk` and `@protontech/crypto` read-only (`x-pm-appversion: external-drive-protonphotohub@0.1.0`), protected by a per-launch `X-Connector-Secret` and backed by the OS keyring with an AES-256-GCM encrypted-file fallback.
- `web/` — Vite + React + TypeScript PC web interface (Timeline + Hybrid Smart Search, Tag chips, Save as Smart Collection, interactive Lightbox face tagging, People + Quick Label onboarding + Re-match faces, Collections/Smart Collections, Events, Settings & LAN Pairing).

### Architecture & Docs

- **Domain Glossary**: [`CONTEXT.md`](CONTEXT.md)
- **Agent Guide**: [`AGENTS.md`](AGENTS.md)
- **ADRs**:
  - [`0001-proton-native-thumbnails-first-local-hub.md`](docs/adr/0001-proton-native-thumbnails-first-local-hub.md)
  - [`0002-python-core-with-isolated-ts-proton-sidecar.md`](docs/adr/0002-python-core-with-isolated-ts-proton-sidecar.md)
- **Research**: [`docs/research/2026-12-20-proton-photos-local-ai.md`](docs/research/2026-12-20-proton-photos-local-ai.md)
- **Deployment Guide**: [`docs/deployment.md`](docs/deployment.md) — native `systemd --user`, Tailscale WireGuard/LAN access, Docker Compose CPU/GPU, backups, and hardening
- **Governance & Legal**: [`LICENSE`](LICENSE) (Apache-2.0), [`NOTICE`](NOTICE), [`SECURITY.md`](SECURITY.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), [`CHANGELOG.md`](CHANGELOG.md)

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
   `.env.example` documents every `HubSettings` option, including sync reconciliation, OCR, face prototypes, batched indexing (`HUB_INDEX_BATCH_SIZE`), video thumbnail faces (`HUB_DETECT_VIDEO_FACES`), and offline GPS Places (reverse-geocoded locally with the bundled GeoNames dataset; zero network calls).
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

- Host PC loopback requests (`127.0.0.1` / `::1`) work without login. Loopback detection uses only the direct socket peer; spoofed `X-Forwarded-For` / `Forwarded` headers are ignored, and loopback `Host`/`Origin`/`Sec-Fetch-Site` headers are validated against DNS-rebinding and cross-site access. A loopback connection carrying a configured trusted-proxy `Host` (`HUB_PUBLIC_URL` / `HUB_TRUSTED_PROXY_HOSTS`) is downgraded to remote Pairing Token auth.
- To accept paired devices on your trusted LAN or tailnet, bind with `--host 0.0.0.0` (or `HUB_HOST=0.0.0.0`) firewalled to `lo` and your trusted interface (such as `tailscale0`), or bind directly to your Tailscale IP. For HTTPS, keep the hub on loopback and run `tailscale serve --bg 8787` with `HUB_PUBLIC_URL=https://hub.example.ts.net`: pairing cookies become `Secure`, loopback-only admin routes stay blocked behind the proxy, and the UI installs as a smartphone PWA. See [`docs/deployment.md`](docs/deployment.md) for reverse proxy requirements.
- Generate a short-lived 6-digit single-use PIN and SVG QR pairing code (default TTL 300 seconds) in **Settings → Generate pairing PIN**; pairing links default to `HUB_PUBLIC_URL` when set.
- Clients exchange the PIN via `POST /api/v1/pairing/exchange` with `{ "pin": "123456", "device_name": "Living Room TV" }`:
  - **Paired browsers:** the exchange sets an `HttpOnly; SameSite=Lax; Path=/` cookie (`pph_pairing_token`, with `Secure` set over HTTPS) and the web UI never stores the token in `localStorage` or URLs. Cookie-authenticated `POST`/`PATCH`/`DELETE` requests are protected by `Origin` and `Sec-Fetch-Site` CSRF checks.
  - **Non-browser API clients:** send `Authorization: Bearer <token>` using the `token` returned in the JSON exchange response. Pairing Tokens are never accepted in URL query parameters.
- Check session state with `GET /api/v1/pairing/session`; **Unpair** (or `POST /api/v1/pairing/logout`) clears the cookie and revokes that device immediately.
- Revoke any device at any time in **Settings → Paired Devices → Revoke** (loopback-only admin API). PIN exchange is rate-limited per client IP and globally.

## Deployment

Pre-built deployment recipes live in [`docs/deployment.md`](docs/deployment.md):

- Native Linux/WSL2 with `systemd --user` (and `loginctl enable-linger`) plus WSL2 CUDA notes and keyring/encrypted-file session storage.
- Tailscale WireGuard/LAN binding, `tailscale serve` HTTPS trusted-proxy recipe and reverse proxy requirements, and the pairing walkthrough for phones and TVs.
- Docker Compose (CPU default, optional NVIDIA GPU build via `INSTALL_ML=true`) with headless encrypted session storage and SQLite backup/restore.
- Security hardening checklist — never expose raw port `8787` to the public internet.

## Verification Commands

```bash
# Build proton-connector first on a fresh checkout so hub supervisor tests find dist/
npm --prefix services/proton-connector run typecheck
npm --prefix services/proton-connector run build
npm --prefix services/proton-connector test
uv run --directory services/hub ruff check src tests
uv run --directory services/hub pytest
npm --prefix web test
npm --prefix web run build
```

## Privacy Notes

- Zero telemetry: no images, embeddings, biometric vectors, metadata, or search queries leave your machine.
- Proton Drive is accessed **read-only**; Collections, Smart Collections, Events, Person labels, and Pairing Token hashes live solely in your local `data/` directory (gitignored).
- Pairing Tokens are stored only as SHA-256 hashes and can be revoked immediately. Keep `data/`, `.env`, and session files private and use full-disk encryption.

## License & Contributing

Proton Photo Hub is released under the [Apache License 2.0](LICENSE). See [`NOTICE`](NOTICE) for the unofficial-project disclaimer and third-party notices, [`CONTRIBUTING.md`](CONTRIBUTING.md) for offline development and verification steps, [`SECURITY.md`](SECURITY.md) for private vulnerability reporting and the local threat model, and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) for community expectations.
