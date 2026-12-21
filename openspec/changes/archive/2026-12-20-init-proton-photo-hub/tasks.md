# Tasks

## 1. Monorepo & Project Scaffolding

- [x] 1.1 Create `services/hub/` Python 3.12 package layout managed by `uv` (`pyproject.toml`, `src/proton_photo_hub/`, `tests/`) with FastAPI, Pydantic Settings, SQLite/`sqlite-vec`, Pillow, NumPy, HDBSCAN, and pytest dependencies; verify `uv run pytest --version` succeeds inside `services/hub/`.
- [x] 1.2 Create `services/proton-connector/` Node 24 TypeScript package (`package.json`, `tsconfig.json`, `src/`, `test/`) with strict TypeScript config and build/test scripts; verify `npm run build` and `npm test` execute cleanly.
- [x] 1.3 Scaffold `web/` Vite + React + TypeScript application (`package.json`, `tsconfig.json`, `vite.config.ts`, `src/`) with router and API client placeholder; verify `npm run build` produces `web/dist/`.
- [x] 1.4 Implement typed hub configuration (`config.py`) covering data dir, cache limit (default 2 GB), sync interval (15–30 min), ML backend (`real`/`stub`), face threshold/margin, Event gap/min-count, source (`proton`/`local_folder`), and host/port, plus `.env.example`; verify unit tests cover defaults and env overrides.

## 2. Local SQLite & sqlite-vec Storage Layer

- [x] 2.1 Implement versioned SQLite schema migrations (`db/schema.py`) enabling WAL mode, foreign keys, `sqlite-vec` extension loading, relational tables (`media_items`, `people`, `face_clusters`, `face_detections`, `collections`, `collection_items`, `events`, `event_items`, `sync_state`, `original_cache`, `pairing_pins`, `paired_devices`), and `vec0` virtual tables (`vec_media_semantic` 768d, `vec_face_embeddings` 512d); verify migration tests create all tables and pass idempotent re-runs.
- [x] 2.2 Implement single-writer database repositories (`db/repositories.py`) for Media Items, sync cursor state, vector upserts/lookups, LRU cache records, People/Face Clusters/Detections, Collections/Events, and Pairing records; verify unit tests cover CRUD, vector round-trip similarity, and soft-delete exclusion queries.

## 3. Isolated Proton Connector Sidecar & Local-Folder Source

- [x] 3.1 Implement the TypeScript loopback HTTP sidecar (`services/proton-connector/src/server.ts`) enforcing `X-Connector-Secret` and exposing `/health`, `/auth/status`, `/auth/login`, `/sync/timeline`, `/media/{uid}/thumbnail`, and `/media/{uid}/original`; verify unit tests pass with a mock Proton adapter (including secret rejection and `x-pm-appversion` header assertion).
- [x] 3.2 Implement the Proton SDK adapter (`services/proton-connector/src/protonAdapter.ts`) wrapping `ProtonDrivePhotosClient` read-only (`iterateTimeline`, `iterateThumbnails`/`downloadThumbnail` preferring `Type2` fallback `Type1`, original streaming, browser/2FA login persisted in OS keyring); verify TypeScript build passes and adapter unit tests cover cursor paging, `Type2`→`Type1` fallback, and read-only contract.
- [x] 3.3 Implement Python `MediaSource` protocol (`sources/base.py`), `ProtonSidecarSource` (`sources/proton_sidecar.py`), and `LocalFolderSource` (`sources/local_folder.py` generating WebP thumbnails and extracting capture timestamps/EXIF); verify tests pass for both sources including offline ingestion from fixture images/videos.

## 4. Sync Engine, Bounded LRU Cache & Soft-Delete Reconciliation

- [x] 4.1 Implement resumable sync coordinator (`sync/engine.py`) with single-flight concurrency guard, configurable periodic scheduler (15–30 min), idempotent batch cursor persistence, and HD/standard thumbnail file storage under `data/thumbnails/`; verify tests cover interrupted cursor resume, overlapping trigger handling, and thumbnail fallback.
- [x] 4.2 Implement on-demand original streaming and bounded LRU disk cache (`sync/cache.py`, default 2 GB limit); verify tests prove cache hits avoid re-fetching, LRU eviction removes oldest originals when cap is exceeded, and thumbnails/index rows remain intact.
- [x] 4.3 Implement soft-deletion reconciliation (`sync/engine.py`) marking removed UIDs soft-deleted, pruning cached thumbnails/originals, and preserving named `Person` records and centroids; verify unit tests assert deleted items disappear from active queries while named `Person` rows remain.

## 5. Local AI Indexing Pipeline

- [x] 5.1 Implement `SemanticEmbedder` protocol (`ml/embeddings.py`) with modular `EmbeddingGemma 2` 440M text+vision loader (`audio_config=None`, task prefixes, L2-normalized 768d output, auto CUDA/CPU provider) and deterministic stub embedder; verify tests validate vector shape, normalization, prefix formatting, and zero outbound requests in stub mode.
- [x] 5.2 Implement `FaceAnalyzer` protocol (`ml/faces.py`) with `InsightFace` `buffalo_l` ONNX loader (RetinaFace + ArcFace 512d normalized embeddings, auto CUDA/CPU provider) and deterministic stub analyzer; verify tests validate bounding box + 512d embedding output and zero-face handling.
- [x] 5.3 Implement asynchronous resumable batch indexer (`ml/indexer.py`) running semantic + face extraction on synced photos, skipping video-frame/audio indexing (thumbnail-only), isolating corrupt thumbnails as failed without halting the batch, and skipping already-indexed items at the current model version; verify unit tests cover batch resume, video skip, and corrupt-image isolation.
- [x] 5.4 Implement incremental face matcher and background `HDBSCAN` clusterer (`ml/clustering.py`) auto-assigning faces to named `Person` centroids above threshold (`0.62`) and margin (`0.05`), pooling unassigned non-locked, non-ignored detections into `Face Cluster`s, and exposing a retroactive-matching pass triggered on Person creation/update; verify unit tests cover confident auto-assignment, ambiguous-face pooling, retroactive unclustered noise pull-in, and preservation of manual overrides.

## 6. Hybrid Search, People Curation, Collections & Auto-Events

- [x] 6.1 Implement deterministic query hint parser (`search/parser.py`) extracting known `Person` names (case-insensitive, longest match) and date/year hints (`YYYY`, `YYYY-MM`, simple season/year terms) plus residual semantic text; verify unit tests cover multi-person, date, and pure-scene queries.
- [x] 6.2 Implement SQL-prefiltered hybrid search engine (`search/engine.py`) combining parsed and explicit filters (multi-Person AND, date range, media type, Collection, Event, soft-delete exclusion), exact NumPy cosine scoring on filtered candidates (or `sqlite-vec` KNN when unfiltered), capture-time fallback ranking, and stable pagination; verify unit tests prove no post-filter KNN starvation and deterministic pagination.
- [x] 6.3 Implement People & Face Cluster curation service (`grouping/people.py`) supporting largest-first unnamed cluster listing, cropped face preview generation (`data/thumbnails/faces/<detection_id>.webp`), name, merge, split, reassign (`manual_lock=1`), direct unclustered Face Detection tagging (locked Person creation/assignment + retroactive pull-in), and ignore (`ignored=1`) with centroid recomputation; verify unit tests confirm ordering, crop output, retroactive pull-in, edit persistence across re-clustering runs, and ignored cluster exclusion.
- [x] 6.4 Implement manual Collections and dynamic saved-query Smart Collections (`grouping/collections.py`) plus automatic time-gap Event grouping (`grouping/events.py`, default >12h gap, min 3 items, preserving user-edited titles on refresh); verify unit tests cover dynamic Smart Collection updates after new sync/naming and Event title preservation.

## 7. LAN API & PIN/QR Device Pairing

- [x] 7.1 Implement pairing and auth middleware (`api/auth.py`) trusting only direct socket loopback (`127.0.0.1`/`::1`) while ignoring spoofed `X-Forwarded-For` headers, SHA-256 hashed Bearer `Pairing Token` validation, 5-minute single-use 6-digit PIN + QR payload issuance, token exchange, device listing, and immediate revocation; verify security tests cover loopback bypass, header spoofing 401, expired/reused PIN 401, and immediate revocation 401.
- [x] 7.2 Implement versioned `/api/v1/*` FastAPI routers (`api/routes/`) for health, sync/auth, media thumbnails & streaming originals, hybrid search, people/clusters, face crops (`GET /api/v1/faces/{id}/crop`), direct face tagging, collections/smart collections, events, and pairing, plus OpenAPI schema export; verify API tests cover all endpoints and validate the exported OpenAPI JSON.

## 8. PC Web UI & Single-Command Launcher

- [x] 8.1 Build shared API client, app shell, navigation, and Timeline + Hybrid Smart Search view (`web/src/`) with parsed-hint chips, clickable Person chips, date/type filters, thumbnail grid, and on-demand full-resolution lightbox with interactive face overlays for direct tagging of unclustered/unnamed faces; verify component tests and `npm run build` pass.
- [x] 8.2 Build People/Face Cluster curation view (largest-first unnamed clusters with sample face crops, guided Quick Label walkthrough with Name/Merge/Ignore/Skip, plus merge, split, reassign, ignore), manual & Smart Collections view, and Events view with inline title editing (`web/src/`); verify component tests and `npm run build` pass.
- [x] 8.3 Build Settings view for Proton auth/login status, sync trigger/interval/progress, LRU cache stats, and LAN PIN/QR pairing + device revocation (`web/src/`); verify component tests and `npm run build` pass.
- [x] 8.4 Implement unified `proton-photo-hub serve` CLI launcher (`cli.py`) starting FastAPI, spawning/supervising the TS sidecar with a random `X-Connector-Secret` (when `source=proton`), serving built `web/dist`, and cleanly shutting down child processes on `SIGINT`/`SIGTERM`; verify automated lifecycle test confirms startup health and zero orphaned child processes on shutdown.

## 9. End-to-End Integration Verification & Runbook

- [x] 9.1 Write and run an end-to-end integration test (`services/hub/tests/test_e2e_local.py`) exercising `LocalFolderSource` + stub ML pipeline across sync → index → face curation (name/merge/split/ignore, unclustered face tagging, and retroactive pull-in) → hybrid search → Smart Collection → auto-Event rename + refresh → LAN PIN pairing/exchange/revocation → soft-delete reconciliation; verify `uv run pytest` passes 100%.
- [x] 9.2 Write `README.md` documenting prerequisites (Python 3.12/`uv`, Node 24, `libsecret` for Proton), quickstart with both `local_folder` and `proton` modes, ML backend options (`stub`/`real`, CPU/CUDA), LAN pairing setup, and architecture/ADR links; verify documented offline quickstart commands run cleanly as written.

## Workflow follow-up

- Execute Phase 3 cross-axis code review (Standards & Spec) once all tasks above pass.
- Present Gate 2 (ship/PR approval) and Gate 3 (learn & archive OpenSpec change) after review findings are resolved.
