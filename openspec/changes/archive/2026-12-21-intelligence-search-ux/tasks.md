# Tasks: Intelligence & Search UX

## 1. Schema, Config, and Repositories
- [x] 1.1 Add migration `005_person_prototypes` (DDL executed individually inside `Database.transaction()`) in `services/hub/src/proton_photo_hub/db/schema.py`.
- [x] 1.2 Add `face_max_prototypes` (`default=5`, `ge=1`, `le=20`) and `index_video_thumbnails` (`default=True`) to `HubSettings` in `services/hub/src/proton_photo_hub/config.py`.
- [x] 1.3 Add prototype CRUD/count helpers (`replace_person_prototypes`, `list_prototypes_for_person`, `list_all_prototypes`, `count_prototypes_by_person`, `count_unassigned_detections`) in `services/hub/src/proton_photo_hub/db/repos/people.py` (and model support in `db/models.py` if needed).
- [x] 1.4 Extend `MediaRepository.list_pending_index` with `include_skipped_videos_with_thumbnails: bool = False`, and add `get_index_counts()` and `list_tag_counts()` in `services/hub/src/proton_photo_hub/db/repos/media.py`.

## 2. Multi-Prototype Face Recognition & Rematch API
- [x] 2.1 Implement deterministic `_compute_prototypes` (farthest-point seeding, `0.80` diversity gate, spherical K-means refinement, `count >= 2` or `manual_lock` guard, `count DESC` sort) in `services/hub/src/proton_photo_hub/ml/clustering.py`.
- [x] 2.2 Update `recompute_person_centroid`, `match_embedding`, and vectorized `retroactive_match_unassigned` to use per-Person max cosine across prototypes with ambiguity margin enforced against the 2nd-best distinct Person (falling back to `[person.centroid]` when no prototype rows exist).
- [x] 2.3 Add `FaceClusteringService.rebuild_all_prototypes_and_rematch()` and `PeopleService.rematch_unassigned_faces()` in `services/hub/src/proton_photo_hub/grouping/people.py`.
- [x] 2.4 Wire `max_prototypes=settings.face_max_prototypes` in `services/hub/src/proton_photo_hub/api/context.py`, expose `POST /api/v1/people/rematch`, and include `prototype_count` in `_serialize_person` in `services/hub/src/proton_photo_hub/api/routes/people.py`.

## 3. Video Thumbnail Semantic Indexing
- [x] 3.1 Update `VisualIndexer` in `services/hub/src/proton_photo_hub/ml/indexer.py` to accept `index_video_thumbnails: bool = True`, embed video preview thumbnails into `vec_media_semantic`, mark valid videos `indexed` at the unchanged `model_version`, mark missing video thumbnail files `failed`, and keep videos strictly excluded from face detection and OCR.
- [x] 3.2 Wire `index_video_thumbnails=settings.index_video_thumbnails` in `services/hub/src/proton_photo_hub/api/context.py`.
- [x] 3.3 Add `GET /api/v1/index/status` (`require_hub_access`) and `POST /api/v1/index/run` (`require_loopback_only`, `limit` `1..2000`) in `services/hub/src/proton_photo_hub/api/routes/sync.py`.

## 4. Date Range Tokens & Search Tags Endpoint
- [x] 4.1 Add calendar-validated `from:YYYY-MM-DD` and `to:YYYY-MM-DD` parsing in `services/hub/src/proton_photo_hub/search/parser.py`.
- [x] 4.2 Add `GET /api/v1/search/tags` (`require_hub_access`) in `services/hub/src/proton_photo_hub/api/routes/search.py`.

## 5. Web UI
- [x] 5.1 Add `SearchTagCount`, `RematchPeopleResponse`, `IndexStatusResponse`, `listSearchTags()`, `rematchPeople()`, `getIndexStatus()`, `runIndex()`, and optional `prototype_count` on `Person` in `web/src/api/client.ts`.
- [x] 5.2 Update `web/src/pages/TimelinePage.tsx`: load and render clickable Tag filter chips (`selectedTags` + `Clear tags`), add `searchRequestIdRef` race guard to `runSearch`, and add inline **Save as Smart Collection** form serializing active query/filters (`tag:`, `has:text`, `type:`, `from:`, `to:`, Person names).
- [x] 5.3 Update `web/src/pages/PeoplePage.tsx` with the header **Re-match faces** button, busy state, summary toast, and reload.
- [x] 5.4 Adjust minimal layout styles in `web/src/styles.css` if needed for the inline Smart Collection form and tag chip row.

## 6. Tests & Verification
- [x] 6.1 Add pytest coverage for migration v5, multi-prototype diversity/outlier/determinism, distinct-Person margin protection, `POST /api/v1/people/rematch`, override preservation, video thumbnail indexing (no face/OCR, unchanged `model_version`, missing file marked `failed`), `GET /api/v1/index/status` & `POST /api/v1/index/run`, `from:`/`to:` parser tokens, `GET /api/v1/search/tags`, and semantic search returning indexed videos.
- [x] 6.2 Add Vitest coverage in `web/src/__tests__/` for Timeline Tag chips, inline Save as Smart Collection serialization + creation, race-guard safety, and People page **Re-match faces** button + feedback.
- [x] 6.3 Run `uv run --directory services/hub pytest && uv run --directory services/hub ruff check src tests`, `npm --prefix services/proton-connector test && npm --prefix services/proton-connector run typecheck`, and `npm --prefix web test && npm --prefix web run build`.
