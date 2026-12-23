# people-and-grouping Delta Specification

## MODIFIED Requirements

### Requirement: Automatic time-gap Event grouping
The system SHALL group non-deleted Media Items into Events by capture-time gap (default 12 hours, min 3 items). Auto-generated titles SHALL prepend the dominant resolved Place when available (e.g., `"Munich · Jul 12 – Jul 14, 2025"`). User-edited titles MUST survive refreshes, and Event listing SHALL support pagination, year/title filters, available years, and cover thumbnail URLs.

#### Scenario: Capture-time gap forms distinct Events
- **WHEN** four photos are captured within 3 hours on Friday and three photos are captured 18 hours later on Saturday
- **THEN** the system produces two distinct Events covering Friday and Saturday respectively

#### Scenario: Auto-generated Event title includes dominant offline Place
- **WHEN** an Event has no `custom_title` and most of its geotagged items resolve to city `"Munich"`
- **THEN** the Event title is formatted with `"Munich · "` followed by its date or date span

#### Scenario: Custom Event title preserved on refresh
- **WHEN** a user renames an Event to "Lake Weekend" and new sync data or Places backfill triggers an Event refresh
- **THEN** the matching Event retains the title "Lake Weekend" rather than reverting to a generated Place/date title

#### Scenario: Paginated and filtered Event listing returns covers and total count
- **WHEN** a client requests `GET /api/v1/events?limit=20&offset=0&year=2025&q=Lake`
- **THEN** the hub returns only matching Events for that page along with `total`, `limit`, `offset`, `years`, and a `cover_thumbnail_url` for each Event with an active cover item

## ADDED Requirements

### Requirement: Cluster face inspection and batch cherry-pick curation
The hub SHALL expose `GET /api/v1/clusters/{cluster_id}/faces` for paginated inspection of all Face Detections inside a cluster, `POST /api/v1/faces/assign` to assign selected Face Detections to an existing or newly created Person, and `POST /api/v1/faces/ignore` to ignore selected Face Detections, locking manual overrides and retiring emptied clusters.

#### Scenario: Inspect paginated faces inside a mixed cluster
- **WHEN** a client requests `GET /api/v1/clusters/{cluster_id}/faces?limit=120&offset=0`
- **THEN** the hub returns `cluster_id`, `total`, `limit`, `offset`, and face entries with media metadata, bbox, confidence, `crop_url`, and `thumbnail_url` (or `404` if the cluster does not exist)

#### Scenario: Batch assign cherry-picked faces to a Person
- **WHEN** a client posts `{"detection_ids": [1, 2], "person_id": 7}` (or `"person_name": "Alex"`) to `POST /api/v1/faces/assign`
- **THEN** those detections are locked to that Person, any emptied source clusters are retired, affected Person prototypes are recomputed, retroactive matching runs, and the updated Person payload is returned

#### Scenario: Batch ignore selected faces
- **WHEN** a client posts `{"detection_ids": [3, 4]}` to `POST /api/v1/faces/ignore`
- **THEN** those detections are marked `ignored=1, person_id=NULL, cluster_id=NULL, manual_lock=1`, affected Person centroids are recomputed, emptied clusters are retired, and `{"ignored_count": 2}` is returned

### Requirement: Offline GPS Places resolution and backfill
The hub SHALL resolve synced GPS coordinates completely offline using `reverse-geocode`, exposing `GET /api/v1/places/status` and loopback-only `POST /api/v1/places/backfill` while never transmitting coordinates over the network. Invalid, out-of-range, or null-island `(0.0, 0.0)` coordinates MUST be marked `place_resolved = 1` with `NULL` place columns so backfill terminates cleanly.

#### Scenario: Backfill resolves valid coordinates and enriches Events
- **WHEN** a loopback client invokes `POST /api/v1/places/backfill?limit=2000` on active geotagged items with `place_resolved = 0`
- **THEN** valid coordinates populate `place_city`, `place_region`, `place_country`, and `place_resolved = 1`, invalid/null-island coordinates are marked `place_resolved = 1` with `NULL` place fields, Events refresh when any row updates, and status counts are returned

#### Scenario: Backfill endpoint is loopback-only
- **WHEN** a non-loopback paired LAN client invokes `POST /api/v1/places/backfill`
- **THEN** the hub rejects the request with HTTP `403`
