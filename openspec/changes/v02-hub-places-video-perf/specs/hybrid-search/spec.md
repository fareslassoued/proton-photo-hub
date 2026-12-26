# hybrid-search Delta Specification

## MODIFIED Requirements

### Requirement: Deterministic query hint parsing
The system SHALL deterministically parse free-text search queries to extract known Person names (case-insensitively), date/year hints (`from:YYYY-MM-DD`, `to:YYYY-MM-DD`), explicit `place:` tokens, known offline Place names (>= 3 chars), and metadata filters, returning structured filters and residual semantic text. The hub SHALL expose active tag counts via `GET /api/v1/search/tags` and Place counts via `GET /api/v1/search/places`.

#### Scenario: Person name and year extracted from natural query
- **WHEN** the user searches for "Sarah beach 2024" and "Sarah" is a named Person
- **THEN** the system parses Person filter "Sarah", year range 2024-01-01 through 2024-12-31, and residual semantic query "beach"

#### Scenario: Explicit place token parsed into place filter
- **WHEN** the user searches for `place:"New York" sunset`
- **THEN** the system parses `place_contains` as `"New York"` and residual semantic query `"sunset"`

#### Scenario: Known offline Place extracted from natural query
- **WHEN** active Media Items include resolved city `"Munich"` and the user searches for `"Sarah Munich 2025"`
- **THEN** the system parses Person `"Sarah"`, Place `"Munich"`, year `2025`, and empty residual semantic text

#### Scenario: Explicit from and to date tokens parsed into UTC bounds
- **WHEN** the user searches for `from:2024-06-01 to:2024-06-15 beach`
- **THEN** the system parses `date_from` as `2024-06-01T00:00:00+00:00`, `date_to` as `2024-06-15T23:59:59+00:00`, and residual semantic query "beach"

#### Scenario: Tag counts exclude soft-deleted Media Items
- **WHEN** a client requests `GET /api/v1/search/tags`
- **THEN** the hub returns active Proton tags and counts sorted by count descending then tag name ascending, excluding soft-deleted Media Items

#### Scenario: Place counts exclude soft-deleted Media Items
- **WHEN** a client requests `GET /api/v1/search/places`
- **THEN** the hub returns active resolved Place labels and counts sorted by count descending then label ascending, excluding soft-deleted Media Items

#### Scenario: Pure scene query leaves filters empty
- **WHEN** the user searches for "sunset over mountains" with no matching Person name, Place name, or date token
- **THEN** the system keeps structured filters empty and sends "sunset over mountains" for semantic ranking

### Requirement: Structured filter combination
The system SHALL allow combining explicit Person(s), Place, date range, media type, tag, Collection, and Event filters with an optional semantic query, intersecting multiple Person filters so returned items include all selected Persons and ranking both photos and thumbnail-indexed videos when eligible. Soft-deleted Media Items MUST always be excluded.

#### Scenario: Place filter combines with Person and media type
- **WHEN** the user filters by `place=Munich`, `person_id`, and `media_type=video`
- **THEN** only non-deleted video Media Items matching both that Person (including video thumbnail face detections) and Place `"Munich"` are returned

#### Scenario: Multi-person AND filter with semantic ranking
- **WHEN** the user selects Persons "Mom" and "Leo" and enters residual query "birthday cake"
- **THEN** only non-deleted Media Items containing both "Mom" and "Leo" are eligible and ranked by semantic similarity to "birthday cake"

#### Scenario: Video filter combines with semantic ranking
- **WHEN** the user filters by `media_type=video` with semantic text "birthday cake" and videos have indexed preview thumbnails
- **THEN** matching thumbnail-indexed video Media Items are returned ordered by semantic similarity descending

#### Scenario: Soft-deleted item excluded from search
- **WHEN** a Media Item matching all filters and semantic query has been soft-deleted
- **THEN** that item does not appear in search results

## ADDED Requirements

### Requirement: Timeline years, Memories, and visually similar discovery
The hub SHALL expose `GET /api/v1/media/years`, `GET /api/v1/media/memories`, and `GET /api/v1/media/{uid}/similar` backed solely by local SQLite and `sqlite-vec` data, registering literal routes `/media/years` and `/media/memories` before `/media/{uid}`.

#### Scenario: Years endpoint returns descending active counts
- **WHEN** a client requests `GET /api/v1/media/years`
- **THEN** the hub returns active year counts sorted by `year DESC` (supporting optional `media_type` filtering)

#### Scenario: Memories endpoint excludes current year and respects window_days
- **WHEN** a client requests `GET /api/v1/media/memories?month=7&day=12&window_days=1&limit=24`
- **THEN** the hub returns active items captured near July 12 from prior years (excluding the current year) ordered by capture time descending along with distinct matching `years`

#### Scenario: Similar endpoint returns nearest visual neighbors excluding self
- **WHEN** a client requests `GET /api/v1/media/{uid}/similar?limit=12&min_score=0.72`
- **THEN** the hub returns active items with cosine similarity at or above `min_score` sorted descending (excluding `uid` itself and deleted items), returns empty `items` if the source has no embedding, and returns `404` if `uid` does not exist or is deleted

### Requirement: Original download disposition and private thumbnail caching
The hub SHALL support `download=true` on `GET /api/v1/media/{uid}/original` to emit `Content-Disposition: attachment` and SHALL return `Cache-Control: private, max-age=604800` on thumbnail and face-crop responses.

#### Scenario: Download parameter switches disposition to attachment
- **WHEN** a client requests `GET /api/v1/media/{uid}/original?download=1`
- **THEN** the response includes `Content-Disposition: attachment; filename=...` (with RFC 5987 UTF-8 fallback for non-ASCII names)

#### Scenario: Thumbnail and crop responses carry private cache header
- **WHEN** a client fetches `GET /api/v1/media/{uid}/thumbnail` or `GET /api/v1/faces/{detection_id}/crop`
- **THEN** the response includes `Cache-Control: private, max-age=604800`
