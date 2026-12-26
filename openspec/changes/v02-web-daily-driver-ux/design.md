# Design: v02-web-daily-driver-ux

## Locked Shared API Contract (Wave 1 — Must Match Track A Exactly)

1. **`MediaItem` & `MediaDetail` additive fields:**
   - `place_city: string | null`
   - `place_region: string | null`
   - `place_country: string | null`
   - `place_label: string | null` (`"City, Country"` when both present and distinct, else `place_city || place_region || place_country || null`)
   - Videos may now return populated `faces: FaceOverlay[]` in `MediaDetail` (detected from preview thumbnail).
2. **`GET /api/v1/media/{uid}/original`:**
   - Adds optional query param `download: bool = false`. When `download=true` (`?download=1`), `Content-Disposition` uses `attachment; filename=...` instead of `inline; filename=...`.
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
   - `POST /api/v1/index/run?limit=500` picks up pending items, previously skipped videos with thumbnails, and already-indexed videos with `video_faces_checked = 0`.
6. **Discovery & Daily-Driver UX Endpoints:**
   - `GET /api/v1/media/years?media_type=...` (`require_hub_access`) → `{ "years": [{ "year": 2026, "count": 1420 }, ...] }` sorted by `year DESC`.
   - `GET /api/v1/media/memories?month=...&day=...&window_days=0&limit=24` (`require_hub_access`, `window_days` 0..3, `limit` 1..100) → `{ "month": int, "day": int, "items": MediaItem[], "years": int[] }`.
   - `GET /api/v1/media/{uid}/similar?limit=12&min_score=0.72` (`require_hub_access`, `limit` 1..50, `min_score` 0.0..1.0) → `{ "source_uid": str, "items": (MediaItem & { "score": float })[] }`.
   - `GET /api/v1/clusters/{cluster_id}/faces?limit=120&offset=0` (`require_hub_access`, `limit` 1..500) → `{ "cluster_id": int, "total": int, "limit": int, "offset": int, "faces": [{ "id": int, "media_id": int, "media_uid": str, "filename": str, "captured_at": str, "bbox": { "x": float, "y": float, "w": float, "h": float }, "confidence": float, "crop_url": str, "thumbnail_url": str }] }`.
   - `POST /api/v1/faces/assign` (`require_hub_access`) body `{ "detection_ids": int[], "person_id"?: int, "person_name"?: str }` → returns serialized `Person`.
   - `POST /api/v1/faces/ignore` (`require_hub_access`) body `{ "detection_ids": int[] }` → returns `{ "ignored_count": int }`.

## Frontend Design & Compatibility Guidelines

### API Client (`web/src/api/client.ts`)
- Add optional fields `place_city?: string | null`, `place_region?: string | null`, `place_country?: string | null`, `place_label?: string | null` on `MediaItem`, and `place_contains?: string | null` on `ParsedQuery`.
- Add `place?: string` to `searchMedia(params)`.
- Add `detect_video_faces?: boolean`, `index_batch_size?: number`, and `videos_pending_face_scan?: number` on `IndexCounts` / `IndexStatusResponse` (optional so existing mocks continue compiling cleanly).
- Add typed functions:
  - `listSearchPlaces(): Promise<{ places: SearchPlaceCount[] }>`
  - `getPlacesStatus(): Promise<PlacesStatus>`
  - `backfillPlaces(limit = 2000): Promise<PlacesBackfillResponse>`
  - `listMediaYears(mediaType?: string): Promise<{ years: YearCount[] }>`
  - `listMemories(params?: { month?: number; day?: number; window_days?: number; limit?: number }): Promise<MemoriesResponse>`
  - `findSimilarMedia(uid: string, params?: { limit?: number; min_score?: number }): Promise<SimilarMediaResponse>`
  - `listClusterFaces(clusterId: number, params?: { limit?: number; offset?: number }): Promise<ClusterFacesResponse>`
  - `assignFaces(payload: { detection_ids: number[]; person_id?: number; person_name?: string }): Promise<Person>`
  - `ignoreFaces(detectionIds: number[]): Promise<{ ignored_count: number }>`
- Add helper `getOriginalDownloadUrl(originalUrl: string): string` appending `download=1` safely (handling existing `?`).

### Backward Compatibility with Existing Vitest Suites
- Always call new optional endpoints (`listSearchPlaces`, `listMediaYears`, `listMemories`, `getPlacesStatus`, `getIndexStatus`) inside `try/catch` or `typeof api.fn === "function"` checks (matching the existing `getOcrStatus` pattern in `SettingsPage.tsx`) so existing tests that stub only the original endpoints keep passing with zero regressions.

### Timeline UX (`web/src/pages/TimelinePage.tsx`)
- **Memories ("On This Day") strip:** Rendered on the default unfiltered Timeline when `memories.items.length > 0`, showing compact thumbnail cards labeled with year (`captured_at.slice(0, 4)`) that open directly in the Lightbox.
- **Place filter chips:** Show up to 8 resolved places (`Places:` row with fold/expand toggle if > 8, matching People chip UX). Clicking a chip toggles `selectedPlace` and calls `runSearch({ place })`. Display `Place: <value>` in the `Parsed:` chip strip whenever `parsed.place_contains` is set.
- **Smart Collection serialization:** When `selectedPlace` is set and not already present as `place:` or literal word in `query`, serialize `place:"<city or value>"` (quoted if it contains spaces) into `buildSmartQuery()`.
- **Year quick-jump rail:** When `years.length > 1`, display a compact horizontal/sticky row of year chips (`All`, `2026 (1420)`, `2025 (980)`, ...) that sets `dateFrom = YYYY-01-01` and `dateTo = YYYY-12-31` and triggers `runSearch(...)` immediately (clicking active year or `All` clears both).
- **Sticky month/year headers:** Group `results` into `YYYY-MM` sections (e.g., `December 2026`) **ONLY** when no semantic query is active (`!parsed?.semantic_text`) so relevance-ranked semantic search stays in pure score order!
- **Auto infinite scroll:** Attach an `IntersectionObserver` sentinel below the grid ONLY when `typeof IntersectionObserver !== "undefined"` and `results.length < total && !loading && !loadingMore`, triggering the same append callback as the **Load more** button (keeping the button visible as a manual/keyboard fallback).

### Lightbox UX (`web/src/components/Lightbox.tsx`)
- **Next/Prev prefetch:** When `detail` loads and `hasNavigation`, silently prefetch the immediately adjacent items (`currentIndex - 1`, `currentIndex + 1`) using `api.getMediaDetail(uid)` (cached/deduped in a ref or ignored on error) and warm browser image cache with `new Image().src = item.thumbnail_url` when `thumbnail_url` is available.
- **Download original:** Render `<a className="button-link secondary" href={api.getOriginalDownloadUrl(detail.original_url)} download={detail.filename}>Download</a>` in the header alongside Close.
- **Face overlay toggle & video faces:** Add a `Hide faces` / `Show faces` button when `detail.faces.length > 0` (default hidden). For photos, keep clickable positioned `.face-box` overlays; for videos with `detail.faces.length > 0`, show clickable face chips below the video player (so clicking any video face tags/splits it just like photo boxes without blocking video player controls!).
- **On This Day navigation & H.264 video fallback:** Opening an item from the "On This Day" Memories strip navigates across the Memories list in the Lightbox. When browser `<video>` playback fails (e.g., HEVC in Firefox), the Lightbox automatically falls back to `GET /api/v1/media/{uid}/original?transcode=h264` (on-demand fragmented H.264/AAC stream via `ffmpeg`).
- **Place badge:** Render `detail.place_label` (e.g. `📍 Munich, Germany` or plain crisp chip `Place: Munich, Germany`) in the metadata row when present.
- **Find similar drawer:** Add a **Find similar** button in the metadata/header bar that fetches `api.findSimilarMedia(detail.uid)` and shows an inline strip of visually similar thumbnails with similarity % badges; clicking a similar item navigates the Lightbox to it. Reset `similarItems`/`similarOpen` whenever `mediaUid` changes.

### People Cluster Face Inspector (`web/src/pages/PeoplePage.tsx`)
- Add an **Inspect faces** button on every Unnamed Face Cluster card (and in Quick Label).
- Opens a modal/drawer (or expandable panel) calling `listClusterFaces(cluster.id, { limit: 120, offset: 0 })` with **Load more** pagination when `faces.length < total`.
- Each face tile shows the cropped face image, capture date/filename, and a checkbox (plus **Select all** / **Clear selection** controls).
- Batch action bar when `selectedFaceIds.length > 0`:
  - Existing person dropdown + **Assign selected** (`assignFaces({ detection_ids, person_id })`)
  - New person name input + **Create & assign** (`assignFaces({ detection_ids, person_name })`)
  - **Split to new cluster** (`splitFaces(detection_ids)`)
  - **Ignore selected** (`ignoreFaces(detection_ids)`)
- Shows busy state, disables controls during mutation, shows success/error toast, refreshes cluster faces (closing cleanly if cluster becomes empty/retired), and refreshes People + unnamed clusters lists.

### Settings Controls (`web/src/pages/SettingsPage.tsx`)
- Inside **Sync & Local Indexing**, display `counts.videos_pending_face_scan` (when available) and an **Index pending** button calling `api.runIndex(500)` (disabled for paired LAN clients or while running).
- Add a **Places (Offline GPS)** card showing `resolved / geotagged_total` geotagged items resolved (`pending` pending, `distinct_places` places) and a loopback-only **Resolve places** button calling `api.backfillPlaces(2000)` with busy state and inline summary.

### Build & Config Guardrails
- Do NOT touch `web/vite.config.ts`, `web/vitest.config.ts`, or `web/tsconfig.json`.
- Note: `jsdom@31.3.0` + `vitest@5.1.2` are already installed on `main`; use standard Testing Library assertions.
