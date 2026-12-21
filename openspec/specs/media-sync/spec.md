# media-sync Specification

## Purpose

Synchronizes Media Items and thumbnails read-only from Proton Photos or a local development folder, streams full-resolution originals on demand through a bounded cache, and reconciles remote deletions locally.

## Requirements

### Requirement: Read-only source synchronization
The system SHALL synchronize Media Item metadata and thumbnails from the configured source using a resumable cursor without modifying remote Proton Drive contents. When fetching thumbnails, the system SHALL request the high-definition preview variant and fall back to the standard thumbnail variant if unavailable.

#### Scenario: Initial resumable sync
- **WHEN** a sync run is interrupted after processing a batch of Media Items
- **THEN** the next sync run resumes from the persisted cursor and does not duplicate already-synced Media Items

#### Scenario: Thumbnail variant fallback
- **WHEN** a Media Item has no high-definition preview thumbnail available
- **THEN** the system fetches and stores the standard thumbnail variant and marks the item as synced

### Requirement: Sync triggers and scheduling
The system SHALL support both manual sync triggers and a configurable periodic polling interval defaulting to between 15 and 30 minutes, with early-stop incremental sync on routine runs and automatic full reconciliation on a configurable interval defaulting to 24 hours (plus an explicit manual full-reconcile trigger). The system MUST ensure that overlapping sync runs cannot execute concurrently.

#### Scenario: Overlapping manual trigger rejected or coalesced
- **WHEN** a user triggers a manual sync while another sync run is already active
- **THEN** the system does not start a second concurrent sync run and reports that synchronization is in progress

#### Scenario: Periodic poll runs after interval
- **WHEN** automatic polling is enabled and the configured interval elapses with no active sync
- **THEN** the system starts an incremental sync run

#### Scenario: Routine incremental sync stops early on known pages
- **WHEN** a recent full reconciliation has already completed within the configured reconcile interval and a routine sync encounters a timeline page where all Media Items already exist locally with thumbnails
- **THEN** the sync run stops without walking remaining older timeline pages, clears the cursor, and preserves the last full reconciliation timestamp

#### Scenario: Full reconciliation runs on schedule or manual trigger
- **WHEN** no full reconciliation has completed within the configured reconcile interval or the user requests a full reconcile via `POST /api/v1/sync/run?full=true`
- **THEN** the sync run walks the entire timeline, reconciles remote deletions, and updates the persisted last full reconciliation timestamp

#### Scenario: Interrupted multi-page run resumes to completion
- **WHEN** a previous sync run was interrupted with a saved non-null cursor
- **THEN** the next sync run resumes from that saved cursor and finishes walking remaining pages instead of stopping early

### Requirement: Proton authentication and local development connector
The system SHALL authenticate with Proton using browser-based login supporting two-factor authentication and persist session credentials in the operating system secret store without accepting or storing plaintext passwords. The system SHALL also support a local-folder connector implementing the same read-only contract for offline development and testing.

#### Scenario: Headless or 2FA Proton sign-in
- **WHEN** the user initiates Proton authentication
- **THEN** the system presents a browser sign-in flow supporting two-factor verification and stores only the resulting session material in the OS secret store

#### Scenario: Offline local-folder connector
- **WHEN** the hub is configured with the local-folder connector pointing at a directory of images and videos
- **THEN** synchronization, thumbnail generation, and full-resolution streaming work without network access or Proton credentials

### Requirement: On-demand full-resolution streaming with bounded LRU cache
The system SHALL stream full-resolution Media Items on demand only when requested by a client, storing fetched originals in a bounded local LRU cache defaulting to 2 GB. Cache hits SHALL support HTTP byte-range requests (`206 Partial Content` and `Accept-Ranges: bytes`), while cache misses SHALL stream `200 OK` (`Accept-Ranges: none`) while populating the cache. Evicting cached originals MUST leave thumbnails, metadata, and search indexes intact.

#### Scenario: Cache hit avoids re-fetching from Proton
- **WHEN** a client requests the full-resolution file for a Media Item already present in the cache
- **THEN** the hub serves the cached file directly with `X-Cache-Status: HIT` and updates its last-accessed timestamp

#### Scenario: Cache hit honors HTTP Range requests
- **WHEN** a client sends `Range: bytes=0-15` for a Media Item already present in the local original cache
- **THEN** the hub responds with HTTP `206 Partial Content`, `Accept-Ranges: bytes`, a matching `Content-Range` header, and only the requested byte slice

#### Scenario: Cache miss streams 200 OK while populating cache
- **WHEN** a client requests an uncached Media Item original
- **THEN** the hub streams HTTP `200 OK` with `X-Cache-Status: MISS` and `Accept-Ranges: none` while writing the original to the bounded LRU cache

#### Scenario: LRU eviction enforces cache limit
- **WHEN** caching a newly requested original would exceed the configured cache size limit
- **THEN** the system evicts the least-recently-used cached originals until usage fits within the limit while retaining their thumbnails and index records

### Requirement: Soft-deletion reconciliation
The system SHALL mark Media Items removed from the remote source as soft-deleted locally, exclude them from browsing and search results, and remove their cached thumbnails and originals. Soft-deletion MUST preserve named Person records and their stored representations.

#### Scenario: Deleted remote photo pruned locally
- **WHEN** a reconciliation pass confirms a previously synced Media Item no longer exists on the remote source
- **THEN** the item is marked soft-deleted, excluded from timeline and search queries, and its cached thumbnail and original files are deleted while named Persons remain intact

#### Scenario: Reconciled deletion preserves Person
- **WHEN** all synced photos containing a named Person except one or all are soft-deleted
- **THEN** the named Person record remains visible in the People list with its updated Media Item count
