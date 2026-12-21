# hybrid-search Delta Specification

## MODIFIED Requirements

### Requirement: Deterministic query hint parsing
The system SHALL deterministically parse free-text search queries to extract known Person names (case-insensitively), supported date or year hints including explicit `from:YYYY-MM-DD` and `to:YYYY-MM-DD` range tokens, and metadata filters, returning both the extracted structured filters and the residual semantic query text. The hub SHALL also expose active non-deleted Proton tag counts via `GET /api/v1/search/tags`.

#### Scenario: Person name and year extracted from natural query
- **WHEN** the user searches for "Sarah beach 2024" and "Sarah" is a named Person
- **THEN** the system parses Person filter "Sarah", year range 2024-01-01 through 2024-12-31, and residual semantic query "beach"

#### Scenario: Explicit from and to date tokens parsed into UTC bounds
- **WHEN** the user searches for `from:2024-06-01 to:2024-06-15 beach`
- **THEN** the system parses `date_from` as `2024-06-01T00:00:00+00:00`, `date_to` as `2024-06-15T23:59:59+00:00`, and residual semantic query "beach"

#### Scenario: Tag counts exclude soft-deleted Media Items
- **WHEN** a client requests `GET /api/v1/search/tags`
- **THEN** the hub returns active Proton tags and counts sorted by count descending then tag name ascending, excluding soft-deleted Media Items

#### Scenario: Pure scene query leaves filters empty
- **WHEN** the user searches for "sunset over mountains" with no matching Person name or date token
- **THEN** the system keeps structured filters empty and sends "sunset over mountains" for semantic ranking

### Requirement: Structured filter combination
The system SHALL allow combining explicit Person(s), date range, media type, tag, Collection, and Event filters with an optional semantic query, intersecting multiple Person filters so returned items include all selected Persons and ranking both photos and thumbnail-indexed videos when eligible. Soft-deleted Media Items MUST always be excluded.

#### Scenario: Multi-person AND filter with semantic ranking
- **WHEN** the user selects Persons "Mom" and "Leo" and enters residual query "birthday cake"
- **THEN** only non-deleted Media Items containing both "Mom" and "Leo" are eligible and ranked by semantic similarity to "birthday cake"

#### Scenario: Video filter combines with semantic ranking
- **WHEN** the user filters by `media_type=video` with semantic text "birthday cake" and videos have indexed preview thumbnails
- **THEN** matching thumbnail-indexed video Media Items are returned ordered by semantic similarity descending

#### Scenario: Soft-deleted item excluded from search
- **WHEN** a Media Item matching all filters and semantic query has been soft-deleted
- **THEN** that item does not appear in search results
