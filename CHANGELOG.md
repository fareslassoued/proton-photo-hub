# Changelog

All notable changes to Proton Photo Hub will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Trusted loopback reverse-proxy HTTPS (`HUB_PUBLIC_URL`, `HUB_TRUSTED_PROXY_HOSTS`):**
  supports running behind `tailscale serve` or a local TLS proxy while strictly
  downgrading proxied loopback requests to Pairing Token auth, enforcing
  `Secure` cookies and proxy-aware CSRF checks, failing closed on unexpected
  forwarding headers on direct loopback, and resolving rate-limit IPs from the
  rightmost valid `X-Forwarded-For` entry. Adds `public_url` to
  `GET /api/v1/pairing/devices` and `pair_url` (`<hub_url>/#pair=<pin>`) to
  `POST /api/v1/pairing/pins`.
- **Installable Smartphone PWA & shell-only service worker:** adds
  `manifest.webmanifest`, brand SVG/PNG icons (including maskable and Apple
  touch icons), Apple/mobile web app meta tags, `sw.js` (strictly bypassing
  `/api/`, non-GET, and cross-origin requests and caching only HTML shell and
  static assets), `beforeinstallprompt` **Install app** action, `pph-*` cache
  cleanup on **Unpair**, and explicit MIME/`Cache-Control` headers in FastAPI.
- **Local SVG QR pairing & optional scanner:** renders QR codes client-side as
  zero-network SVG in Settings with an editable **Hub URL for QR** input and
  copyable pairing link; adds automatic `#pair=<6-digit>` hash extraction
  (immediately stripped via `history.replaceState` with 1-tap confirmation) and
  an optional `BarcodeDetector` + `getUserMedia` **Scan QR code** flow with
  reliable camera track cleanup.
- **Mobile-first responsive layout & touch Lightbox:** repositions the single
  primary `<nav>` as a fixed bottom tab bar with inline SVG icons and safe-area
  insets at `<= 720px`, uses a 3-column photo grid and `16px` zoom-safe inputs
  at `<= 640px`, and adds a full-screen mobile Lightbox with swipe-down dismiss
  guarded against scrolling and multi-touch gestures.
- **Docs & deployment:** updated `.env.example`, `compose.yaml`, `README.md`,
  `docs/deployment.md`, and `AGENTS.md` with the `tailscale serve` HTTPS recipe
  and trusted-proxy contract.

## [0.2.0] - 2026-12-26

### Added

- **Offline GPS → Places:** 100% local reverse geocoding via `reverse-geocode`
  (GeoNames KDTree, zero network calls, invalid/null-island coordinates marked
  resolved with empty place fields). Adds migration v6 place columns/indexes,
  `GET /api/v1/places/status`, loopback-only `POST /api/v1/places/backfill`,
  `GET /api/v1/search/places`, `place:` / `place="City, Country"` and
  natural-language place search, Place badges/chips in the UI, and dominant
  Place prefixes on auto-generated Event titles (custom titles preserved).
- **Video thumbnail face detection:** optional local InsightFace pass on cached
  video preview thumbnails (`HUB_DETECT_VIDEO_FACES=true`, zero extra Proton
  downloads) with no re-embedding of already-indexed videos and no
  `index_model_version` bump; exposes `video_faces_checked` backfill state and
  `counts.videos_pending_face_scan` in `GET /api/v1/index/status`.
- **Faster local indexing:** batched multimodal GPU embeddings
  (`HUB_INDEX_BATCH_SIZE=8`, CUDA `bf16`/`fp16` autocast, threaded image decode,
  corrupt-item isolation and per-item fallback) with unchanged embedding
  parity, plus composite SQLite indexes and immutable
  `Cache-Control: private, max-age=604800` headers on thumbnails and face crops.
- **Daily-driver discovery & UX:**
  - Timeline: sticky month headers in chronological mode, Year quick-jump rail
    (`GET /api/v1/media/years`), guarded infinite scroll, "On This Day"
    Memories strip (`GET /api/v1/media/memories`), and clickable Place chips.
  - Lightbox: Next/Prev prefetch, **Download original**
    (`?download=1` → `Content-Disposition: attachment`), face boxes hidden by
    default with a Show/Hide toggle, On This Day Memories strip navigation,
    Place badge, video face chips, automatic `?transcode=h264` fallback via
    `ffmpeg` for unsupported browser video codecs (e.g., HEVC in Firefox), and
    1-click **Find similar** (`GET /api/v1/media/{uid}/similar`).
  - People: cluster face inspector (`GET /api/v1/clusters/{id}/faces`) with
    cherry-pick **Split / Assign / Ignore** actions (`POST /api/v1/faces/assign`,
    `POST /api/v1/faces/ignore`) that detach curated faces, preserve manually
    locked overrides, recompute prototypes, and retire emptied clusters.
  - Settings: Places backfill status/control and pending video-face scan
    counters/controls.
- **Docs & packaging:** updated `.env.example`, `compose.yaml`, README,
  `CONTEXT.md` (`Place`), `AGENTS.md` (WSL2 `ffmpeg` and `(0.0, 0.0)` GPS
  gotchas), and `NOTICE` (offline GeoNames CC-BY attribution); moved OpenSpec
  workflow specs out of git into a maintainer-local store.

## [0.1.0] - 2026-12-21

Initial open-source release of Proton Photo Hub: a local-first, private AI hub
for encrypted Proton Drive Photos libraries with a Python FastAPI core, an
isolated Node 24 TypeScript Proton Connector sidecar, and a Vite/React PC web
interface.

### Added

- **Core platform**
  - Read-only Proton Connector sidecar wrapping `@protontech/drive-sdk` and
    `@protontech/crypto` on loopback with a per-launch `X-Connector-Secret`,
    plus an offline `local_folder` source.
  - Resumable thumbnail-first timeline sync with soft-deletion reconciliation,
    bounded LRU cache for streamed full-resolution originals, and single-command
    `proton-photo-hub serve` launcher that supervises the sidecar.
  - Local SQLite (WAL) + `sqlite-vec` storage with 768-d semantic and 512-d
    biometric face embeddings; optional real local ML with EmbeddingGemma 2 and
    InsightFace `buffalo_l`, plus deterministic offline stubs for tests and
    development.
  - Hybrid Smart Search combining Person-name and date-hint parsing with
    structured filters and semantic vector ranking.
  - Person and Face Cluster curation (name, merge, split, reassign, ignore,
    manual overrides), manual Collections, saved-query Smart Collections, and
    automatic time-gap Events with editable titles.
  - Loopback host access without login and 6-digit single-use PIN/QR LAN
    pairing with revocable per-device Pairing Tokens; optional RapidOCR text
    extraction.
  - PC web interface covering Timeline, Hybrid Smart Search, Lightbox, People
    and unnamed Face Cluster onboarding, Collections, Events, Settings, and LAN
    pairing.
- **Milestone 1 — Sync, streaming, auth, and browsing scale**
  - True incremental sync with periodic full reconciliation every 24 hours
    (`HUB_SYNC_RECONCILE_INTERVAL_HOURS`), manual **Full reconcile**
    (`POST /api/v1/sync/run?full=true`), and resumable interrupted multi-page
    runs.
  - HTTP `Range` (`206 Partial Content`, `Accept-Ranges: bytes`) serving for
    cached originals with `X-Cache-Status: HIT`; cache misses stream as
    `200 OK` with `Accept-Ranges: none` and `X-Cache-Status: MISS`.
  - **BREAKING**: Cookie-backed LAN browser authentication. Pairing exchange
    sets an `HttpOnly; SameSite=Lax; Path=/` cookie (`pph_pairing_token`,
    `Secure` over HTTPS) alongside the JSON token for non-browser API clients,
    adds `GET /api/v1/pairing/session` and `POST /api/v1/pairing/logout`, adds
    CSRF checks for cookie-authenticated mutations, and removes `?token=`
    query-parameter authentication and `localStorage` token storage. Existing
    paired LAN browsers must re-pair once.
  - Paginated, year/title-filterable Events API and UI with cover thumbnails;
    paginated **People → View photos**; Lightbox Prev/Next/Esc keyboard and
    touch swipe navigation across Timeline, People, Collections, and Events.
  - OCR disabled by default (`HUB_OCR_ENABLED=false`); manual OCR batch controls
    in Settings become active when `HUB_OCR_ENABLED=true` is configured.
- **Milestone 2 — Intelligence and search UX**
  - Multi-prototype face recognition: up to `HUB_FACE_MAX_PROTOTYPES` (default
    `5`) diverse prototypes per Person with distinct-Person ambiguity checks,
    `prototype_count` in the People API, and on-demand
    `POST /api/v1/people/rematch` plus **Re-match faces** in the People UI.
  - Video thumbnail semantic indexing (`HUB_INDEX_VIDEO_THUMBNAILS=true`):
    video preview thumbnails are embedded and indexed at the unchanged
    `index_model_version` without re-indexing photos, while videos remain
    excluded from face detection and OCR. Adds `GET /api/v1/index/status` and
    loopback-only `POST /api/v1/index/run`.
  - `GET /api/v1/search/tags` tag counts and clickable Timeline Tag filter
    chips, plus calendar-validated `from:YYYY-MM-DD` / `to:YYYY-MM-DD` search
    syntax.
  - Inline 1-click **Save as Smart Collection** from the Timeline, serializing
    the active query, Person, Tag, media type, OCR text, and date filters into a
    canonical `smart_query`.
- **Milestone 3 — Open-source standards and packaging**
  - Apache-2.0 [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE) with unofficial
    Proton AG disclaimer, third-party ML model weight notices, and Proton SDK
    acknowledgment.
  - Governance and templates: [`SECURITY.md`](SECURITY.md),
    [`CONTRIBUTING.md`](CONTRIBUTING.md),
    [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), GitHub issue forms, and a pull
    request template.
  - GitHub Actions CI workflow running Hub lint/tests, Proton Connector
    typecheck/tests, and Web tests/build on pushes to `main` and pull requests.
  - Refreshed [`README.md`](README.md) and [`.env.example`](.env.example).
  - Deployment packaging: multi-stage [`Dockerfile`](Dockerfile) (optional
    `INSTALL_ML=true`), `.dockerignore`, [`compose.yaml`](compose.yaml), and
    [`docs/deployment.md`](docs/deployment.md) covering `systemd --user`,
    Tailscale WireGuard/LAN pairing, Docker Compose CPU/GPU, headless session
    storage, backup/restore, and security hardening.
