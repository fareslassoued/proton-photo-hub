# Proposal: Intelligence & Search UX

## Why

Live library usage (~18,800 Media Items, 59 named Persons) surfaced three high-value gaps blocking daily search and face-curation quality:

1. Single mean-centroid face matching leaves ~6,331 Face Detections unassigned across age, angle, and lighting variations.
2. 1,718 synced video Media Items already have local preview thumbnails on disk but are skipped from semantic indexing.
3. 7,517 Media Items already carry synced Proton tags (`favorites`, `screenshots`, `selfies`, etc.) that are not surfaced as clickable Timeline chips, and users cannot save an active Timeline search/filter set directly as a Smart Collection.

## What Changes

- **Multi-prototype face recognition**: Add migration `005_person_prototypes` (`person_prototypes` table) and `HUB_FACE_MAX_PROTOTYPES` (default `5`). Compute up to `K` diverse L2-normalized prototypes per Person via deterministic spherical K-means with farthest-point seeding (diversity cosine gate `0.80`, outlier guard keeping prototypes with `count >= 2` or containing any `manual_lock=1` Face Detection, while keeping `people.centroid_blob` populated for compatibility). Score candidates by max cosine across each Person's prototypes while checking the ambiguity margin against the best prototype of the 2nd-best distinct Person. Add `POST /api/v1/people/rematch` and a **Re-match faces** button on the People page.
- **Video thumbnail semantic search**: Add `HUB_INDEX_VIDEO_THUMBNAILS` (default `true`). Embed video preview thumbnails into `vec_media_semantic` and mark them `indexed` while strictly excluding videos from face detection, OCR, video-frame extraction, and audio indexing. Automatically pick up previously-`skipped` videos with `thumbnail_path IS NOT NULL` in resumable batches **without bumping `index_model_version`** (so already-indexed photos are never re-indexed). Add `GET /api/v1/index/status` and loopback-only `POST /api/v1/index/run`.
- **Timeline tag chips & 1-click Save as Smart Collection**: Add `GET /api/v1/search/tags` (counts of active non-deleted Proton tags), add `from:YYYY-MM-DD` and `to:YYYY-MM-DD` deterministic range syntax to `search/parser.py`, render clickable Tag filter chips on Timeline, and add an inline 1-click **Save as Smart Collection** workflow on Timeline that serializes active query + Person/Tag/media-type/OCR/date filters into a canonical `smart_query`.

## Out of Scope

- Offline GPS reverse geocoding / Places search (deferred to v0.2).
- Video frame extraction, audio transcription, or face detection/OCR on videos.
- OCR model replacement.
- Root open-source governance, CI, README, `.env.example`, and Docker/deployment packaging (handled in `oss-standards-packaging`).

## Capabilities

### New Capabilities

_(None — all changes refine existing system capabilities.)_

### Modified Capabilities

- `visual-indexing`: Video preview thumbnail semantic indexing without bumping `index_model_version`, and multi-prototype per-Person face matching with distinct-Person margin checks.
- `hybrid-search`: Explicit `from:YYYY-MM-DD` / `to:YYYY-MM-DD` parser syntax, `GET /api/v1/search/tags`, and semantic ranking across thumbnail-indexed videos.
- `people-and-grouping`: On-demand multi-prototype face re-matching (`POST /api/v1/people/rematch`).
- `pc-web-interface`: Timeline Tag filter chips, inline 1-click Save as Smart Collection, and People view Re-match faces control.

## Impact

- Strictly confined to `services/hub/` and `web/` (plus OpenSpec delta specs) — zero edits to root docs, `.env.example`, `.github/`, or Docker files.
- No `index_model_version` bump; existing photo embeddings and manual face overrides remain untouched.
