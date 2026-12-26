# Design: v02-hub-places-video-perf

## Locked Shared API Contract (Wave 1 — Must Match Track B Exactly)

1. **`MediaItem` & `MediaDetail` additive fields:**
   - `place_city: string | null`
   - `place_region: string | null`
   - `place_country: string | null`
   - `place_label: string | null` (`"City, Country"` when both present and distinct, else `place_city || place_region || place_country || null`)
   - Videos may now return populated `faces: FaceOverlay[]` in `MediaDetail` (detected from preview thumbnail).
2. **`GET /api/v1/media/{uid}/original`:**
   - Adds optional query param `download: bool = false`. When `download=true` (`?download=1`), `Content-Disposition` uses `attachment; filename=...` instead of `inline; filename=...` (preserving RFC 5987 UTF-8 `filename*=` handling).
3. **Immutable/long-lived private caching headers:**
   - `GET /api/v1/media/{uid}/thumbnail` and `GET /api/v1/faces/{detection_id}/crop` return `Cache-Control: private, max-age=604800`.
4. **Search & Places:**
   - `GET /api/v1/search` adds query param `place: string | None = None`; `ParsedQuery` adds `place_contains: string | None = None` (parsed from explicit `place:Berlin` / `place:"New York"` or natural-language known city/country >= 3 chars after Person/date/metadata extraction).
   - `GET /api/v1/search/places` (`require_hub_access`) → `{ "places": [{ "label": "Munich, Germany", "city": "Munich", "country": "Germany", "count": 42 }] }` sorted by `(-count, label)`.
   - `GET /api/v1/places/status` (`require_hub_access`) → `{ "geotagged_total": int, "resolved": int, "pending": int, "distinct_places": int }`.
   - `POST /api/v1/places/backfill?limit=2000` (`require_loopback_only`, `ge=1, le=50000`) → `{ "processed": int, "updated": int, "events_refreshed": bool, "status": { "geotagged_total": int, "resolved": int, "pending": int, "distinct_places": int } }`.
5. **Index Status & Video Faces:**
   - `HubSettings` adds `detect_video_faces: bool = True` (`HUB_DETECT_VIDEO_FACES`) and `index_batch_size: int = Field(default=8, ge=1, le=64)` (`HUB_INDEX_BATCH_SIZE`).
   - `GET /api/v1/index/status` stays backwards-compatible and adds top-level `detect_video_faces: bool`, `index_batch_size: int`, and `counts.videos_pending_face_scan: int`.
   - `POST /api/v1/index/run?limit=500` picks up pending items, previously skipped videos with thumbnails, and already-indexed videos with `video_faces_checked = 0` (running face detection ONLY on already-indexed videos without re-embedding them or re-indexing photos).
6. **Discovery & Daily-Driver UX Endpoints** *(CRITICAL: register `/media/years` and `/media/memories` BEFORE `/media/{uid}` in FastAPI!)*:
   - `GET /api/v1/media/years?media_type=...` (`require_hub_access`) → `{ "years": [{ "year": 2026, "count": 1420 }, ...] }` sorted by `year DESC`.
   - `GET /api/v1/media/memories?month=...&day=...&window_days=0&limit=24` (`require_hub_access`, `window_days` 0..3, `limit` 1..100) → `{ "month": int, "day": int, "items": MediaItem[], "years": int[] }` (excludes current year, active items only, ordered `captured_at DESC, uid ASC`).
   - `GET /api/v1/media/{uid}/similar?limit=12&min_score=0.72` (`require_hub_access`, `limit` 1..50, `min_score` 0.0..1.0) → `{ "source_uid": str, "items": (MediaItem & { "score": float })[] }` (404 if `uid` missing/deleted; excludes `uid` itself and deleted items; returns empty `items` if source has no embedding).
   - `GET /api/v1/clusters/{cluster_id}/faces?limit=120&offset=0` (`require_hub_access`, `limit` 1..500) → `{ "cluster_id": int, "total": int, "limit": int, "offset": int, "faces": [{ "id": int, "media_id": int, "media_uid": str, "filename": str, "captured_at": str, "bbox": { "x": float, "y": float, "w": float, "h": float }, "confidence": float, "crop_url": str, "thumbnail_url": str }] }` (404 if cluster missing).
   - `POST /api/v1/faces/assign` (`require_hub_access`) body `{ "detection_ids": int[], "person_id"?: int, "person_name"?: str }` → returns serialized `Person` (400 if empty `detection_ids` or missing both `person_id`/`person_name`; 404 if `person_id` not found; retires emptied source clusters; recomputes prototypes + retroactive match).
   - `POST /api/v1/faces/ignore` (`require_hub_access`) body `{ "detection_ids": int[] }` → returns `{ "ignored_count": int }` (400 if empty; sets `ignored=1, person_id=NULL, cluster_id=NULL, manual_lock=1`; recomputes affected Person centroids and retires emptied clusters).

## Technical Design

### Migration v6 (`services/hub/src/proton_photo_hub/db/schema.py`)
Execute every DDL statement individually inside `Database.transaction()` (never `executescript()`):
- `ALTER TABLE media_items ADD COLUMN place_city TEXT`
- `ALTER TABLE media_items ADD COLUMN place_region TEXT`
- `ALTER TABLE media_items ADD COLUMN place_country TEXT`
- `ALTER TABLE media_items ADD COLUMN place_resolved INTEGER NOT NULL DEFAULT 0 CHECK (place_resolved IN (0, 1))`
- `ALTER TABLE media_items ADD COLUMN video_faces_checked INTEGER NOT NULL DEFAULT 0 CHECK (video_faces_checked IN (0, 1))`
- `CREATE INDEX IF NOT EXISTS idx_media_items_place_resolved ON media_items (place_resolved, deleted_at)`
- `CREATE INDEX IF NOT EXISTS idx_media_items_place_lookup ON media_items (place_city, place_country)`
- `CREATE INDEX IF NOT EXISTS idx_media_items_type_captured ON media_items (media_type, deleted_at, captured_at DESC, uid ASC)`
- `CREATE INDEX IF NOT EXISTS idx_media_items_video_faces ON media_items (media_type, indexed_status, video_faces_checked)`

Add `place_city`, `place_region`, `place_country`, `place_resolved`, `video_faces_checked`, and `@property def place_label(self) -> str | None` to `MediaItemRecord`. Do NOT bump `index_model_version`.

### Offline Reverse Geocoder (`services/hub/src/proton_photo_hub/ml/places.py`)
- Add `reverse-geocode>=1.6` to `services/hub/pyproject.toml` core dependencies (100% offline KDTree over GeoNames data; no outbound network calls).
- Provide `PlaceResult(city, region, country)` and `OfflinePlaceResolver`:
  - Reject `None`, non-finite (`math.isnan`/`math.isinf`), out-of-range (`abs(lat) > 90` or `abs(lon) > 180`), and null-island (`abs(lat) < 1e-4 and abs(lon) < 1e-4`) coordinates cleanly by returning `None`.
  - Round coordinates to 3 decimals (~110m) in an internal lookup cache so burst shots hit memory.
  - Use `reverse_geocode.search(unique_coords)` in batch mode so resolving `7,788` items completes in under a few seconds.
  - Guard against missing `city`/`state`/`country` keys cleanly.
- Provide `format_place_label(city, region, country)` matching the locked contract (`"City, Country"` if both non-empty and `city.lower() != country.lower()`, else `city or region or country or None`).
- Backfill service (`resolve_pending_places(limit=2000)`):
  - Fetches active items with `latitude IS NOT NULL AND longitude IS NOT NULL AND place_resolved = 0`.
  - Marks every processed row `place_resolved = 1` (even when coordinates are invalid/null-island) so backfill terminates cleanly instead of looping forever.
  - Refreshes Events when `updated > 0`.
  - Also invoked opportunistically for newly synced geotagged items inside `run_sync_pipeline` when coordinates exist.

### Event Place Titles (`services/hub/src/proton_photo_hub/grouping/events.py`)
- When auto-generating `title` for a group, compute the dominant non-empty `place_city` (or `place_label` fallback if only region/country is present) across items in the group; if present, format `f"{dominant_place} · {date_range}"` (e.g., `"Munich · Jul 12 – Jul 14, 2025"` or `"Munich · Jul 12, 2025"`).
- Always preserve `custom_title` on matched Events during refresh.

### Batched GPU Semantic Embeddings (`services/hub/src/proton_photo_hub/ml/embeddings.py`)
- Add optional `embed_images(image_paths: list[Path]) -> list[np.ndarray]` method to `StubSemanticEmbedder` and `EmbeddingGemma2Embedder` (keep `embed_image` unchanged for backwards compatibility; `VisualIndexer` checks `hasattr(embedder, "embed_images")` so test doubles implementing only `embed_image` continue working).
- In `EmbeddingGemma2Embedder._load()`: when `self._device == "cuda"`, enable `torch.bfloat16` if `torch.cuda.is_bf16_supported()` else `torch.float16` autocast during `torch.no_grad()` inference (keeping CPU in fp32).
- In `EmbeddingGemma2Embedder.embed_images(paths)`:
  - Decode images concurrently with `ThreadPoolExecutor(max_workers=min(4, len(paths)))` into RGB `PIL.Image` objects.
  - Run a single padded batch forward pass through `processor(images=images, return_tensors="pt")` and mean-pool each sequence output using `attention_mask` if present (otherwise mean over `dim=1`), then truncate to `self.dim` and L2-normalize each row.
  - On batch-level runtime/OOM errors, fall back cleanly to per-item `embed_image` so one unusual image shape never fails the whole batch.

### Video Thumbnail Face Detection & Batched Indexer (`services/hub/src/proton_photo_hub/ml/indexer.py`)
- Add `detect_video_faces: bool = True` and `index_batch_size: int = 8` parameters to `VisualIndexer.__init__` (wired from `HubSettings`).
- Update `MediaRepository.list_pending_index(...)` with `include_video_face_backfill: bool = False`:
  - Matches already-indexed videos (`media_type = 'video' AND indexed_status = 'indexed' AND indexed_model_version = ? AND video_faces_checked = 0 AND thumbnail_path IS NOT NULL AND thumbnail_path != ''`) WITHOUT changing already-indexed photos.
- In `_index_pending_batch_unlocked`:
  - Separate items into:
    1. `video_face_only`: already-indexed videos needing face detection only (skip semantic re-embedding, run `face_analyzer.analyze(thumb_path)`, insert detections + crops, call `clustering.assign_or_queue`, mark `video_faces_checked = 1`, mark `indexed` count only when newly embedded or keep counts accurate; run clustering once at batch end).
    2. `to_embed`: pending photos, pending videos (when `index_video_thumbnails=True`), and previously skipped videos with thumbnails. Decode/verify thumbnails and compute semantic vectors in chunks of `index_batch_size` (falling back per-item on any corrupt/failing image so it is marked `failed` and isolated).
    3. For each successfully embedded photo (or video when `detect_video_faces=True`), run `face_analyzer.analyze(thumb_path)`, preserve `manual_lock=1` / `ignored=1` detections via existing `_match_preserved_detection` logic, save crops, upsert semantic vector, mark `indexed`, and set `video_faces_checked = 1` for videos (keep `video_faces_checked = 0` when `detect_video_faces=False` so enabling it later backfills cleanly).
    4. Keep videos strictly excluded from OCR, frame extraction, and audio indexing.
  - Count `videos_pending_face_scan` in `MediaRepository.get_index_counts()` (active videos with `indexed_status='indexed' AND video_faces_checked=0 AND thumbnail_path IS NOT NULL AND thumbnail_path != ''`).

### Place Search Parsing & Filtering (`services/hub/src/proton_photo_hub/search/{parser,engine}.py`)
- Add `place_contains: str | None = None` to `ParsedQuery` and `SearchFilters`.
- Extend `parse_query(..., known_places: list[str] | None = None)`:
  - First extract explicit `place:"New York"` or `place:Berlin` token (takes precedence, masks span).
  - After metadata, Person, and date extraction, match `known_places` longest-first with word boundaries (`(?<!\w)...(?!\w)`, case-insensitive) only for entries with `len(name.strip()) >= 3` (skip short 2-letter tokens). Mask matched span so place words do not leak into `semantic_text`.
- In `HybridSearchEngine`:
  - Fetch distinct known city/country/region tokens from active resolved items (`place_city`, `place_country`, `place_region`, excluding duplicates) and pass as `known_places` into `parse_query`.
  - In `_resolve_candidate_ids`, filter `place_contains` via case-insensitive substring `LIKE` across `COALESCE(m.place_city,'')`, `COALESCE(m.place_region,'')`, and `COALESCE(m.place_country,'')` with `\`-escaped wildcards (`ESCAPE '\'`).
  - Propagate `place_contains` in Smart Collection intersection too.

### New API Routes & Edge Cases
- **`api/routes/media.py`:**
  - Register `@router.get("/media/years")` and `@router.get("/media/memories")` **ABOVE** `@router.get("/media/{uid}")` so FastAPI never captures `"years"` or `"memories"` as a `uid`.
  - Add `@router.get("/media/{uid}/similar")` using `VectorRepository.get_media_embeddings([item.id])` + `VectorRepository.search_media_semantic(vec, limit=limit + 25)` (filtering out `source_uid`, deleted items, and scores `< min_score`; sorting `(-score, uid)`).
  - Add `download: bool = Query(default=False)` to `GET /media/{uid}/original`.
  - Add `Cache-Control: private, max-age=604800` header to `get_media_thumbnail` (and `get_face_crop` in `api/routes/people.py`).
  - Include `place_city`, `place_region`, `place_country`, and `place_label` in `serialize_media`.
- **`api/routes/search.py`:**
  - Add `place: str | None = Query(default=None)` to `GET /search`.
  - Add `GET /search/places`.
- **`api/routes/places.py` (or in `search.py` / `sync.py`, mounted under `/api/v1`):**
  - `GET /places/status` (`require_hub_access`)
  - `POST /places/backfill` (`require_loopback_only`, `limit: int = Query(default=2000, ge=1, le=50000)`)
- **`api/routes/people.py`:**
  - `GET /clusters/{cluster_id}/faces` (`require_hub_access`, `limit` 1..500, `offset` >= 0; returns 404 if cluster does not exist).
  - `POST /faces/assign` (`require_hub_access`, validates non-empty `detection_ids` and either `person_id` or non-blank `person_name`; retires emptied source clusters; recomputes affected previous + target Person prototypes; runs retroactive scan).
  - `POST /faces/ignore` (`require_hub_access`, validates non-empty `detection_ids`; sets `ignored=1, person_id=NULL, cluster_id=NULL, manual_lock=1`; recomputes affected Person centroids; retires emptied clusters; returns `{"ignored_count": n}`).
- **`api/routes/sync.py`:**
  - Extend `GET /index/status` with `detect_video_faces`, `index_batch_size`, and `counts.videos_pending_face_scan`.
- Update `api/app.py` only if adding a new `places` router module.
