# Design: Intelligence & Search UX

## Context

This change implements Milestone 2 (`intelligence-search-ux`) strictly within `services/hub/` and `web/` so it runs in parallel with Milestone 3 (`oss-standards-packaging`) with zero overlapping files. Existing domain terminology follows `CONTEXT.md`.

## Decisions

### 1. Migration `005_person_prototypes` (`services/hub/src/proton_photo_hub/db/schema.py`)

Execute DDL statements individually inside `Database.transaction()` (never `conn.executescript()`):

1. ```sql
   CREATE TABLE IF NOT EXISTS person_prototypes (
       id INTEGER PRIMARY KEY AUTOINCREMENT,
       person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
       prototype_index INTEGER NOT NULL,
       embedding_blob BLOB NOT NULL,
       detection_count INTEGER NOT NULL DEFAULT 1,
       updated_at TEXT NOT NULL,
       UNIQUE(person_id, prototype_index)
   )
   ```
2. ```sql
   CREATE INDEX IF NOT EXISTS idx_person_prototypes_person
       ON person_prototypes (person_id)
   ```

`people.centroid_blob` remains updated with the overall L2-normalized mean centroid for backwards compatibility; matching falls back to `[person.centroid]` whenever a Person has no rows in `person_prototypes` yet.

### 2. Multi-Prototype Computation & Distinct-Person Margin Matching

- **Config (`config.py`)**:
  - `face_max_prototypes: int = Field(default=5, ge=1, le=20)` (`HUB_FACE_MAX_PROTOTYPES`)
  - `index_video_thumbnails: bool = True` (`HUB_INDEX_VIDEO_THUMBNAILS`)
- **Repository (`db/repos/people.py`, `db/models.py`)**:
  - Add `replace_person_prototypes(person_id: int, prototypes: list[tuple[np.ndarray, int]]) -> None`
  - Add `list_prototypes_for_person(person_id: int) -> list[tuple[np.ndarray, int]]`
  - Add `list_all_prototypes() -> dict[int, list[np.ndarray]]`
  - Add `count_prototypes_by_person() -> dict[int, int]`
  - Add `count_unassigned_detections() -> int`
- **Deterministic `_compute_prototypes` (`ml/clustering.py`)**:
  - Signature: `_compute_prototypes(vectors: np.ndarray, manual_locks: list[bool], max_prototypes: int, diversity_threshold: float = 0.80) -> list[tuple[np.ndarray, int]]`
  - Steps:
    1. L2-normalize every row (`float32`). If `N == 1` or `max_prototypes <= 1`, return `[(l2_normalize(vectors.mean(axis=0)), N)]`.
    2. Deterministic farthest-point seeding: seed 0 is the vector with highest cosine similarity to `l2_normalize(vectors.mean(axis=0))` (lowest index breaks ties). While `len(seeds) < min(max_prototypes, N)`, compute each vector's max cosine similarity to current seeds; choose the vector with the lowest max-similarity (lowest index breaks ties). If that minimum max-similarity `>= 0.80`, stop adding seeds.
    3. Spherical K-means Lloyd refinement (up to 10 iterations): assign each vector to `argmax` cosine similarity against current seeds, recompute L2-normalized cluster means, stop early on assignment convergence.
    4. Support/outlier guard: retain clusters with `count >= 2` OR containing at least one `manual_lock == True` Face Detection. If none pass (e.g., single unlocked detection), fall back to `[(overall_mean, N)]`. Sort retained prototypes by `count DESC` for deterministic ordering.
- **Matching (`match_embedding` and vectorized `retroactive_match_unassigned`)**:
  - Build `(M, D)` prototype matrix across all named Persons (using `person_prototypes`, falling back to `[person.centroid]` when a Person has no prototype rows yet) plus `proto_person_idx` mapping each row to its Person index.
  - Score each candidate per Person via `score(q, p) = max_{k in prototypes(p)} dot(q, proto_{p,k})`.
  - Accept top Person iff `best_score >= threshold` AND (`num_people == 1` OR `best_score - second_best_distinct_person_score >= margin`).
  - `second_best_distinct_person_score` MUST come from a **different** Person, never another prototype belonging to the same Person.
- **On-demand rebuild & rematch**:
  - `FaceClusteringService.rebuild_all_prototypes_and_rematch()` recomputes centroids and prototypes for all named Persons, runs `retroactive_match_unassigned(target_person_id=None)`, runs `cluster_unassigned()`, and returns `{"people_updated": int, "matched_faces": int, "new_clusters": int, "remaining_unassigned": int}`.
  - Expose via `PeopleService.rematch_unassigned_faces()` and `POST /api/v1/people/rematch` (`require_hub_access`).
  - Add `prototype_count: int` to `_serialize_person` in `api/routes/people.py`.

### 3. Video Thumbnail Semantic Search

- **No `index_model_version` bump**: keep `embeddinggemma2-440m+buffalo_l` unchanged so already-indexed photos are never re-indexed.
- **Repository (`db/repos/media.py`)**:
  - Extend `list_pending_index(..., include_skipped_videos_with_thumbnails: bool = False)`: when `True`, SQL includes `(indexed_status = 'pending' OR (indexed_status = 'indexed' AND indexed_model_version != ?) OR (media_type = 'video' AND indexed_status = 'skipped' AND thumbnail_path IS NOT NULL))`.
  - Add `get_index_counts() -> dict[str, dict[str, int]]` returning active counts grouped by `photo` and `video` across `pending`, `indexed`, `skipped`, `failed`, plus `videos_with_thumbnails_skipped`.
- **Indexer (`ml/indexer.py`, `api/context.py`)**:
  - Pass `index_video_thumbnails: bool = True` to `VisualIndexer` (wired from `settings.index_video_thumbnails` in `HubContext.from_settings`).
  - Pass `include_skipped_videos_with_thumbnails=self.index_video_thumbnails` into `list_pending_index`.
  - For `item.media_type == "video"`:
    - If `not self.index_video_thumbnails` or `not item.thumbnail_path`: `mark_skipped` and continue.
    - If `not Path(item.thumbnail_path).exists()`: `mark_failed` and continue (prevents infinite re-pick loops).
    - Otherwise embed `thumb_path` via `self._embedder.embed_image(thumb_path)`, `upsert_media_embedding(item.id, semantic_vec)`, and `mark_indexed(item.id, model_version=self.model_version)`. Never call `_face_analyzer.detect_faces` or OCR on videos.
- **API routes (`api/routes/sync.py`)**:
  - `GET /api/v1/index/status` (`require_hub_access`): returns `{"model_version": ..., "index_video_thumbnails": ..., "counts": ctx.media_repo.get_index_counts()}`.
  - `POST /api/v1/index/run` (`require_loopback_only`, `limit: int = Query(default=500, ge=1, le=2000)`): executes `ctx.indexer.index_pending_batch(limit=limit)` and returns `{"index": asdict(batch), "counts": ctx.media_repo.get_index_counts()}`.

### 4. Timeline Tag Chips, `from:`/`to:` Date Tokens, & 1-Click Save as Smart Collection

- **Tag counts (`db/repos/media.py`, `api/routes/search.py`)**:
  - `MediaRepository.list_tag_counts() -> list[dict[str, object]]`: parses `proton_tags_json` across active items (`deleted_at IS NULL`), returning `[{"tag": str, "count": int}, ...]` sorted by `(-count, tag)`.
  - `GET /api/v1/search/tags` (`require_hub_access`): returns `{"tags": ctx.media_repo.list_tag_counts()}`.
- **Date range tokens (`search/parser.py`)**:
  - In `_extract_date_hints`, recognize `from:YYYY-MM-DD` and `to:YYYY-MM-DD` (case-insensitive, calendar-validated, masked out before remaining date rules).
  - `from:` sets `date_from = f"{y:04d}-{m:02d}-{d:02d}T00:00:00+00:00"`.
  - `to:` sets `date_to = f"{y:04d}-{m:02d}-{d:02d}T23:59:59+00:00"`.
  - Works independently or together without blocking other hints (e.g., recurring weekdays or Person names).
- **Web API client (`web/src/api/client.ts`)**:
  - Add `SearchTagCount`, `RematchPeopleResponse`, `IndexStatusResponse`, `listSearchTags()`, `rematchPeople()`, `getIndexStatus()`, `runIndex(limit?)`, and optional `prototype_count?: number` on `Person`.
- **Timeline UI (`web/src/pages/TimelinePage.tsx`, `web/src/styles.css`)**:
  - Load tags via `api.listSearchTags()` (fail-soft) and render clickable Tag filter chips (`selectedTags` state, passed as `tags` to `api.searchMedia`, plus `Clear tags` chip when selected). Format labels human-readably (e.g. `motion_photos` → `Motion photos`).
  - Guard `runSearch` with a monotonic `searchRequestIdRef` so rapid chip clicks cannot overwrite newer results with stale responses.
  - When any query or filter is active (`query.trim()`, `selectedPersonIds`, `selectedTags`, `hasTextOnly`, `mediaType`, `dateFrom`, `dateTo`), show **Save as Smart Collection** in the results header row.
  - Clicking opens a compact inline form (no `window.prompt`) with an editable collection name prefilled from active query/filters, preview of the generated `smart_query` (combining free text, selected Person names not already present in the query, `tag:<tag>`, `has:text`, `type:<mediaType>`, `from:<dateFrom>`, `to:<dateTo>`), **Save**, and **Cancel**. Submitting calls `api.createCollection({ name, kind: "smart", smart_query })` and shows a dismissible/auto-dismissing inline confirmation notice.
- **People UI (`web/src/pages/PeoplePage.tsx`)**:
  - Add a secondary **Re-match faces** button in the top header row (disabled while running, shows `"Re-matching..."`), calling `api.rematchPeople()`, displaying a toast summary (`Re-matched X faces across Y people (Z new clusters)`), and reloading `people` & `unnamed_clusters`.

## Risks & Trade-offs

- **Prototype proliferation on noisy clusters**: Mitigated by the `0.80` cosine diversity gate and the support guard (`count >= 2` or containing a `manual_lock` detection), capped at `HUB_FACE_MAX_PROTOTYPES` (default `5`).
- **Look-alike / sibling confusion**: Mitigated by always computing the ambiguity margin against the best prototype of the **2nd-best distinct Person**, never against another prototype of the same Person.
- **Missing video thumbnail files on disk**: Mitigated by marking unreadable/missing thumbnail paths `failed` so `list_pending_index` never loops endlessly on them.
- **Existing SQLite databases**: Migration v5 only creates `person_prototypes`; existing `people.centroid_blob` values continue working immediately until `Re-match faces` or a Person update populates prototypes.
