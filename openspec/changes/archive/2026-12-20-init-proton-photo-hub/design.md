# Design

## Context

See [proposal.md](proposal.md) for motivation and [CONTEXT.md](../../../CONTEXT.md) for domain terminology. This design follows [ADR 0001](../../../docs/adr/0001-proton-native-thumbnails-first-local-hub.md) (Proton-native thumbnails-first local hub, read-only by default) and [ADR 0002](../../../docs/adr/0002-python-core-with-isolated-ts-proton-sidecar.md) (Python FastAPI core with isolated Node 24/TypeScript Proton Connector sidecar).

Target environment: primary PC (WSL2/Linux or Windows), Python 3.12 (`uv`), Node.js 24, ~5k–50k Media Items, running when the PC is on. Sandbox dev machine exposes 4 vCPU, 7.8 GiB RAM, and no GPU, so CPU-friendly defaults and deterministic test stubs are essential.

## Goals / Non-Goals

**Goals:**
- Strict local privacy: thumbnails, embeddings, biometric representations, metadata, and search queries never leave the host machine.
- Read-only Proton access isolated behind a narrow replaceable sidecar contract with offline dev parity via `LocalFolderSource`.
- Single-writer SQLite (WAL) + `sqlite-vec` keeping 50k 768-dim vectors inside a single ~200 MB file with sub-50ms hybrid search.
- Clean `/api/v1/*` OpenAPI contract ready for v2 Google TV and v3 smartphone clients.
- Single-command local startup managing the sidecar lifecycle and serving the built PC Web UI.

**Non-Goals:**
- Video-frame or audio embedding indexing (740M full EmbeddingGemma 2) in v1; videos are thumbnail-only.
- Writing albums, tags, or deletions back to Proton Drive.
- Multi-user household accounts, remote internet exposure (Tailscale/VPN deferred to v3), OCR, or EXIF GPS map views in v1.
- Native Google TV or smartphone client apps in v1.

## Monorepo Structure

```text
proton-photo-hub/
├── services/
│   ├── hub/                    # Python 3.12 (uv) FastAPI core, SQLite/sqlite-vec, ML pipeline, CLI launcher
│   └── proton-connector/       # Node 24 TypeScript sidecar wrapping ProtonDriveApps/sdk
├── web/                        # Vite + React + TypeScript SPA (built to web/dist, served by hub)
├── docs/                       # Research notes and ADRs
├── data/                       # Runtime state (gitignored): hub.sqlite, thumbnails/, cache/originals/
└── CONTEXT.md
```

## Decisions

### 1. Single-writer SQLite (WAL) + `sqlite-vec` storage
- **Choice**: One SQLite database (`data/hub.sqlite`) in WAL mode with `sqlite-vec` virtual tables:
  - `vec_media_semantic` (`media_uid`, 768-dim `FLOAT32` L2-normalized semantic embeddings)
  - `vec_face_embeddings` (`detection_id`, 512-dim `FLOAT32` L2-normalized ArcFace embeddings)
  - Relational tables: `media_items`, `people`, `face_clusters`, `face_detections`, `collections`, `collection_items`, `events`, `event_items`, `sync_state`, `original_cache`, `pairing_pins`, `paired_devices`.
- **Rationale**: At 50k items, 768-dim FLOAT32 occupies ~180–210 MB and searches in ~5–15 ms via exact SIMD KNN with zero Docker/Postgres/Qdrant operational overhead. Single-writer access inside the Python core prevents lock contention.
- **Alternatives rejected**: PostgreSQL + pgvector/VectorChord (unnecessary daemon overhead on a personal PC); 256-dim MRL truncation (unnecessary at ≤50k items; full 768-dim keeps maximum recall).

### 2. Isolated TypeScript Proton Connector sidecar behind `MediaSource` protocol
- **Choice**: Node 24 TypeScript HTTP sidecar bound exclusively to `127.0.0.1` on an ephemeral/configured loopback port protected by a per-launch shared secret header (`X-Connector-Secret`). Narrow 6-endpoint contract:
  - `GET /health`
  - `GET /auth/status`
  - `POST /auth/login` (browser/2FA sign-in; OS keyring via `libsecret`/native credential store)
  - `POST /sync/timeline` (cursor-paged read-only metadata + deleted UID reconciliation)
  - `GET /media/{uid}/thumbnail` (requests `Type2` HD preview, falls back to `Type1`)
  - `GET /media/{uid}/original` (streams decrypted full-resolution bytes)
  - Sends required header `x-pm-appversion: external-drive-proton-photo-hub@0.1.0`.
- Python defines a `MediaSource` protocol with two implementations: `ProtonSidecarSource` and `LocalFolderSource` (reads a local folder, extracts capture dates/EXIF, generates WebP thumbnails via Pillow, streams originals).
- **Rationale**: Quarantines Proton's WIP SDK and upcoming cryptographic changes behind one replaceable boundary, while enabling full offline development and automated integration testing without Proton credentials.
- **Alternatives rejected**: Using `proton-drive` CLI (downloads full originals only, no thumbnail-only fetch); porting Proton E2EE crypto to Python (high maintenance & security risk).

### 3. Modular ML pipeline with deterministic test stubs
- **Choice**: Abstract both models behind narrow Python protocols:
  - `SemanticEmbedder`: default `google/embeddinggemma-2` (or `onnx-community/embeddinggemma-2-ONNX`) loaded with `audio_config=None` (440M text+vision encoders only), required task prefixes (e.g., `task: search result | query: ...`), L2-normalized 768-dim output.
  - `FaceAnalyzer`: default `InsightFace` `buffalo_l` ONNX (`RetinaFace` detection + 5-point alignment + `ArcFace` 512-dim normalized embeddings).
  - Auto-selects available execution provider (`CUDAExecutionProvider` if present, otherwise `CPUExecutionProvider`).
  - Deterministic stub implementations selectable via config (`HUB_ML_BACKEND=stub`) for fast CI/unit/integration tests without downloading GB-scale weights.
- **Rationale**: Pairing general multimodal semantics with biometric face vectors enables accurate queries like *"Sarah at the beach 2024"* while keeping tests fast and runnable offline.
- **Alternatives rejected**: EmbeddingGemma 2 alone (cannot reliably distinguish individual family members); CLIP ViT-B-32 (weaker semantic quality and no unified Gemma 4/LiteRT mobile upgrade path).

### 4. Override-safe incremental face matching and HDBSCAN clustering
- **Choice**:
  - Maintain a normalized mean centroid vector per named `Person` (recomputed whenever clusters/detections are curated or linked items are soft-deleted).
  - For each newly extracted `Face Detection`: compute cosine similarity against named `Person` centroids. Auto-assign if top score `>= 0.62` and margin over second-best `>= 0.05` (configurable).
  - Remaining unassigned detections (`manual_lock = 0`, `ignored = 0`) pool for background `HDBSCAN(min_cluster_size=3, metric="euclidean")` over L2-normalized vectors.
  - Manual edits (`name`, `merge`, `split`, `reassign`, `ignore`) set `manual_lock = 1` or `ignored = 1` so future clustering never reverts user curation.
  - **Day-1 onboarding & face crops**: Unnamed Face Clusters are returned ordered by detection count descending; cropped face previews (padded bounding box cut from cached photo thumbnail) are cached under `data/thumbnails/faces/<detection_id>.webp` and served via `GET /api/v1/faces/{detection_id}/crop`.
  - **Retroactive pull-in & Lightbox tagging**: Naming a cluster or directly tagging an unclustered Face Detection (e.g., via Lightbox overlay for relatives with `<3` photos) updates the Person centroid and runs an immediate retroactive scan over unassigned, non-locked, non-ignored detections using the same `>= 0.62` cosine and `>= 0.05` margin thresholds.
- **Rationale**: Avoids costly full-library re-clustering on every sync while guaranteeing user corrections stick permanently.

### 5. SQL-prefiltered Hybrid Smart Search
- **Choice**:
  1. Deterministic query parser matches known `Person` names/aliases (longest-match, case-insensitive) and date/year hints (`YYYY`, `YYYY-MM`, simple season/year phrases) from the input string; remaining tokens form the semantic query.
  2. Merge parsed hints with explicit UI filter chips (multi-Person uses AND intersection; always filters `deleted_at IS NULL`).
  3. If no residual semantic text: return SQL results ordered by `captured_at DESC, uid ASC`.
  4. If residual semantic text is present and no SQL filters are active: query `sqlite-vec` KNN (`vec_media_semantic`) directly.
  5. If both residual semantic text and SQL filters are active: resolve candidate `media_uid`s in SQL first, then score exact cosine similarity in NumPy against their stored 768-dim vectors.
- **Rationale**: Eliminates post-filter KNN starvation (e.g., searching a rare Person + scene where top-K unfiltered results miss every photo of that Person) while staying sub-50ms for ≤50k items.

### 6. Loopback trust and hashed LAN Pairing Tokens
- **Choice**:
  - Middleware inspects the direct ASGI peer socket IP (`request.client.host`). Only `127.0.0.1` and `::1` bypass token authentication; `X-Forwarded-For` / `Forwarded` headers are ignored.
  - `POST /api/v1/pairing/pins` (loopback-only) generates a 6-digit single-use PIN valid for 5 minutes plus a QR payload JSON (`{ "hub_url": ..., "pin": ..., "expires_at": ... }`).
  - `POST /api/v1/pairing/exchange` (LAN-accessible) atomically consumes an unexpired unused PIN and returns a high-entropy Bearer `Pairing Token`, persisted only as a SHA-256 hash in `paired_devices`.
  - Revoking a device sets `revoked_at`, immediately failing subsequent Bearer token checks with HTTP 401.
- **Rationale**: Keeps PC desktop UX zero-friction while blocking casual unauthenticated LAN access and preparing cleanly for Google TV QR pairing in v2.

### 7. Bounded 2 GB LRU cache and unified process launcher
- **Choice**:
  - Cached full-res originals live under `data/cache/originals/<sha256-prefix>/<uid>` tracked in `original_cache` (`size_bytes`, `last_accessed_at`). Before saving a new original, evict least-recently-used rows and unlink files until total bytes + new size `<= cache_max_bytes` (default `2 * 1024^3`).
  - Single CLI entry point `proton-photo-hub serve` binds FastAPI (`127.0.0.1:8787` by default, configurable to `0.0.0.0` for LAN mode), spawns the TS sidecar when `source=proton` with a random per-launch `X-Connector-Secret`, serves `web/dist` static SPA routes, runs background sync/indexing workers, and terminates the child sidecar cleanly on `SIGINT`/`SIGTERM`.

## Risks / Trade-offs

- **[Proton WIP SDK / upcoming crypto migration breaking changes]** → Quarantined inside `services/proton-connector/` behind the 6-endpoint `MediaSource` contract; `LocalFolderSource` keeps development and tests completely decoupled.
- **[Large initial sync interruption or Proton rate limiting]** → Resumable cursor persisted per batch, idempotent `uid` upserts, and exponential backoff on HTTP 429/5xx.
- **[Slow CPU-only indexing on 50k items]** → Loads only the 440M text+vision encoders (`audio_config=None`), supports optional ONNX `q8` quantization, auto-uses CUDA if present, and indexes asynchronously so synced items become searchable incrementally.
- **[Small/blurry faces missed in low-res previews]** → Requests HD `Type2` thumbnails first with `Type1` fallback and exposes manual split/reassign curation in the People view.
- **[Plain HTTP traffic on home LAN]** → Short-lived single-use PINs, SHA-256 hashed revocable per-device Pairing Tokens, and LAN-only scope (VPN/Tailscale recommended for remote smartphone access in v3).
- **[Memory footprint on 8 GB WSL2 host]** → Lazy/unloaded audio encoder, bounded batch sizes, and single-process model reuse (no duplicate worker model copies).
