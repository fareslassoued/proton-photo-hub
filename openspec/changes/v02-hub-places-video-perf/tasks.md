# Tasks: v02-hub-places-video-perf

## 1. Dependencies & Settings
- [x] 1.1 Add `reverse-geocode>=1.6` to `services/hub/pyproject.toml` and sync `services/hub/uv.lock` with `uv sync --directory services/hub --python 3.12`.
- [x] 1.2 Add `detect_video_faces: bool = True` and `index_batch_size: int = Field(default=8, ge=1, le=64)` to `HubSettings` in `services/hub/src/proton_photo_hub/config.py`.

## 2. Schema Migration v6, Models & Repositories
- [x] 2.1 Add `_migration_006_places_video_faces_indexes` in `services/hub/src/proton_photo_hub/db/schema.py` (individual DDL statements inside `Database.transaction()`) adding `place_city`, `place_region`, `place_country`, `place_resolved`, `video_faces_checked`, and the 4 composite indexes.
- [x] 2.2 Extend `MediaItemRecord` (`db/models.py`) with `place_city`, `place_region`, `place_country`, `place_resolved`, `video_faces_checked`, and `place_label` property.
- [x] 2.3 Extend `MediaRepository` (`db/repos/media.py`) with `list_pending_index(include_video_face_backfill=...)`, `videos_pending_face_scan` in `get_index_counts()`, `mark_video_faces_checked()`, `list_pending_places()`, `bulk_update_places()`, `get_place_status()`, `list_place_counts()`, `list_known_place_names()`, `list_years()`, and `list_memories()`.
- [x] 2.4 Extend `PeopleRepository` (`db/repos/people.py`) with paginated cluster face listing (joined with `media_items` metadata) and batch ignore helper.

## 3. Offline Places Resolver & Event Titles
- [x] 3.1 Create `services/hub/src/proton_photo_hub/ml/places.py` with `OfflinePlaceResolver`, `PlaceResult`, `format_place_label`, null-island/out-of-range rejection, coordinate rounding cache, and batch `resolve_pending_places` service method.
- [x] 3.2 Update `services/hub/src/proton_photo_hub/grouping/events.py` to prepend dominant Place (`city`, else `region`/`country`) to auto-generated titles (`"{place} · {date_range}"`) while always preserving `custom_title`.
- [x] 3.3 Wire opportunistic Places resolution into `HubContext` (`api/context.py`) and `run_sync_pipeline` (only when geotagged pending rows exist).

## 4. Batched GPU Embeddings & Video Thumbnail Face Detection
- [x] 4.1 Update `services/hub/src/proton_photo_hub/ml/embeddings.py` with CUDA `bf16`/`fp16` autocast and `embed_images(image_paths)` (threaded decode + padded batch forward pass + attention-mask pooling + per-item fallback) on both `EmbeddingGemma2Embedder` and `StubSemanticEmbedder`.
- [x] 4.2 Update `services/hub/src/proton_photo_hub/ml/indexer.py` to accept `detect_video_faces` and `index_batch_size`, batch semantic embedding with corrupt-item isolation, run face detection on video preview thumbnails when enabled, backfill already-indexed videos with `video_faces_checked = 0` without re-embedding them, and keep `index_model_version` unchanged.

## 5. Place Search Parsing & Filtering
- [x] 5.1 Extend `services/hub/src/proton_photo_hub/search/parser.py` with `place_contains` on `ParsedQuery`, explicit `place:` / `place:"..."` parsing, and natural-language `known_places` matching (`>= 3` chars after Person/date/metadata extraction).
- [x] 5.2 Extend `services/hub/src/proton_photo_hub/search/engine.py` with `place_contains` on `SearchFilters`, SQL `LIKE ... ESCAPE '\'` filtering across `place_city`/`place_region`/`place_country`, Smart Collection intersection, and passing `known_places` to `parse_query`.

## 6. API Routes, Caching & Curation Services
- [x] 6.1 Extend `services/hub/src/proton_photo_hub/grouping/people.py` with `list_cluster_faces`, `assign_detections` (retiring emptied source clusters, recomputing affected previous + target Person prototypes, retroactive match), and `ignore_detections` (locking `ignored=1`, clearing person/cluster, recomputing affected centroids, retiring emptied clusters).
- [x] 6.2 Update `services/hub/src/proton_photo_hub/api/schemas.py` with `AssignFacesRequest` and `IgnoreFacesRequest`.
- [x] 6.3 Update `services/hub/src/proton_photo_hub/api/routes/media.py` to serialize place fields, register `/media/years` and `/media/memories` **before** `/media/{uid}`, add `/media/{uid}/similar`, add `download: bool = False` on `/media/{uid}/original`, and add `Cache-Control: private, max-age=604800` on `/media/{uid}/thumbnail`.
- [x] 6.4 Update `services/hub/src/proton_photo_hub/api/routes/people.py` to add `GET /clusters/{cluster_id}/faces`, `POST /faces/assign`, `POST /faces/ignore`, and `Cache-Control: private, max-age=604800` on `/faces/{detection_id}/crop`.
- [x] 6.5 Update `services/hub/src/proton_photo_hub/api/routes/search.py` (`place` query param + `GET /search/places`), `api/routes/sync.py` (`detect_video_faces`, `index_batch_size`, `videos_pending_face_scan` in `GET /index/status`), and add `api/routes/places.py` (`GET /places/status`, loopback-only `POST /places/backfill`) mounted in `api/app.py`.

## 7. Verification
- [x] 7.1 Add focused offline tests (`services/hub/tests/test_v02_places_video_perf.py` and existing test updates as needed) covering migration v6, offline reverse geocoding (including null-island/invalid coords & loopback-only backfill), Event place titles preserving `custom_title`, `place:` + natural-language search, batched `embed_images` with corrupt-item fallback, video thumbnail face detection & backfill without re-embedding, `/media/years`, `/media/memories` (route precedence + excluding current year), `/media/{uid}/similar`, `/media/{uid}/original?download=1`, `Cache-Control` headers, `/clusters/{id}/faces`, `/faces/assign`, and `/faces/ignore`.
- [x] 7.2 Run `uv run --directory services/hub ruff check src tests`, `uv run --directory services/hub pytest` (all existing + new tests pass with zero warnings), and `openspec validate v02-hub-places-video-perf --strict --no-interactive`.
