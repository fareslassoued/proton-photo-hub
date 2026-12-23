# Proposal: v02-hub-places-video-perf

## Why

Live usage on an ~18.7k-item Proton Drive Photos library surfaced four high-ROI backend gaps:
1. **`7,788` items (~41%) already carry synced GPS coordinates**, yet Places cannot be searched, displayed, or used in Event titles.
2. **`1,718` video preview thumbnails are already cached and semantically indexed**, yet InsightFace never runs on them so `"videos of <person>"` misses every video.
3. **Cold GPU indexing runs sequentially (1 image at a time in fp32)** with per-item writes, taking ~7 hours overnight on an RTX 3070 Laptop GPU.
4. **Daily-driver browsing UX needs lightweight backend endpoints** for Timeline years, "On This Day" memories, visually similar lookup, original download disposition, cluster face inspection/cherry-picking, and long-lived private thumbnail/crop caching.

## What Changes

Strictly scoped to `services/hub/**` (Track A of parallel Wave 1; root docs/packaging updates happen in Wave 2 after Track A + Track B merge):

- **Offline GPS → Places (`reverse-geocode`)**: Add `reverse-geocode` offline KDTree lookup under `ml/places.py`, migration v6 (`place_city`, `place_region`, `place_country`, `place_resolved`), `GET /api/v1/places/status`, loopback-only `POST /api/v1/places/backfill`, `GET /api/v1/search/places`, `place:` + natural-language Place query parsing, and place-enriched auto-generated Event titles (preserving `custom_title`).
- **Video thumbnail face detection (`HUB_DETECT_VIDEO_FACES=true`)**: Run InsightFace on cached video preview thumbnails (zero extra Proton downloads) and backfill already-indexed videos with `video_faces_checked = 0` without re-embedding them or re-indexing photos, keeping `index_model_version` unchanged.
- **Batched GPU indexing & API speed**: Add `HUB_INDEX_BATCH_SIZE=8` with `embed_images(...)` batching, CUDA `bf16`/`fp16` autocast, threaded image decoding, per-item corrupt-image fallback, `Cache-Control: private, max-age=604800` on thumbnails and face crops, and composite SQLite indexes.
- **Daily-driver discovery & curation endpoints**: Register `GET /api/v1/media/years`, `GET /api/v1/media/memories`, `GET /api/v1/media/{uid}/similar`, `GET /api/v1/media/{uid}/original?download=1`, `GET /api/v1/clusters/{cluster_id}/faces`, `POST /api/v1/faces/assign`, and `POST /api/v1/faces/ignore`.

## Capabilities

### Modified Capabilities
- `visual-indexing`: Thumbnail-only video face detection (`HUB_DETECT_VIDEO_FACES`), backfill without re-embedding, and batched GPU semantic embedding with corrupt-item isolation.
- `hybrid-search`: Place extraction & `place:` filtering, `GET /api/v1/search/places`, `GET /api/v1/media/{uid}/similar`, `GET /api/v1/media/years`, and `GET /api/v1/media/memories`.
- `people-and-grouping`: Place-enriched auto-generated Event titles preserving `custom_title`, `GET /api/v1/clusters/{id}/faces`, `POST /api/v1/faces/assign`, `POST /api/v1/faces/ignore`, and offline Places status/backfill.

## Non-Goals (Out of Scope for Track A)

- Changes under `web/**` (owned by Track B `v02-web-daily-driver-ux`).
- Changes under `services/proton-connector/**` or pinned Proton SDK packages.
- Root doc updates (`README.md`, `NOTICE`, `.env.example`, `CHANGELOG.md`) — deferred to Wave 2.
- Full video downloading or multi-frame video sampling.
- External geocoding APIs or any outbound network transfer of GPS coordinates.
- Bumping `HUB_INDEX_MODEL_VERSION`.
