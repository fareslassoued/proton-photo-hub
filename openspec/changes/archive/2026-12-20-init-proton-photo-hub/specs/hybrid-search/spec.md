# Spec Delta

## Purpose

Provides fast, deterministic local search combining automatic Person-name and date-hint parsing with structured filters and semantic similarity ranking across non-deleted Media Items.

## ADDED Requirements

### Requirement: Deterministic query hint parsing
The system SHALL deterministically parse free-text search queries to extract known Person names (case-insensitively) and supported date or year hints, returning both the extracted structured filters and the residual semantic query text.

#### Scenario: Person name and year extracted from natural query
- **WHEN** the user searches for "Sarah beach 2024" and "Sarah" is a named Person
- **THEN** the system parses Person filter "Sarah", year range 2024-01-01 through 2024-12-31, and residual semantic query "beach"

#### Scenario: Pure scene query leaves filters empty
- **WHEN** the user searches for "sunset over mountains" with no matching Person name or date token
- **THEN** the system keeps structured filters empty and sends "sunset over mountains" for semantic ranking

### Requirement: Structured filter combination
The system SHALL allow combining explicit Person(s), date range, media type, Collection, and Event filters with an optional semantic query, intersecting multiple Person filters so returned items include all selected Persons. Soft-deleted Media Items MUST always be excluded.

#### Scenario: Multi-person AND filter with semantic ranking
- **WHEN** the user selects Persons "Mom" and "Leo" and enters residual query "birthday cake"
- **THEN** only non-deleted Media Items containing both "Mom" and "Leo" are eligible and ranked by semantic similarity to "birthday cake"

#### Scenario: Soft-deleted item excluded from search
- **WHEN** a Media Item matching all filters and semantic query has been soft-deleted
- **THEN** that item does not appear in search results

### Requirement: Deterministic ranking and pagination
The system SHALL rank results by semantic similarity descending when residual semantic text is provided, and by capture time descending when only structured filters are provided. Results MUST support pagination with stable ordering across pages.

#### Scenario: Filter-only search sorts newest first
- **WHEN** a user filters by Person "Sarah" with no semantic text
- **THEN** results are returned ordered by capture time descending with deterministic tie-breaking by Media Item identifier

#### Scenario: Paginated search returns consistent total and slices
- **WHEN** a query matches 50 Media Items and the client requests page size 20 with offset 20
- **THEN** the system returns items 21 through 40 along with the total match count and parsed query hints
