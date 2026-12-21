# people-and-grouping Delta Specification

## MODIFIED Requirements

### Requirement: Automatic time-gap Event grouping
The system SHALL automatically group non-deleted Media Items into Events ordered by capture time, starting a new Event whenever consecutive items are separated by more than the configured time gap (default 12 hours) and keeping groups meeting the minimum item count (default 3). User-edited Event titles MUST survive refreshes, and Event listing SHALL support server-side pagination, year and title filtering, available years, and cover thumbnail URLs.

#### Scenario: Capture-time gap forms distinct Events
- **WHEN** four photos are captured within 3 hours on Friday and three photos are captured 18 hours later on Saturday
- **THEN** the system produces two distinct Events covering Friday and Saturday respectively

#### Scenario: Custom Event title preserved on refresh
- **WHEN** a user renames an Event to "Lake Weekend" and new sync data triggers an Event refresh
- **THEN** the matching Event retains the title "Lake Weekend" rather than reverting to a generated date title

#### Scenario: Paginated and filtered Event listing returns covers and total count
- **WHEN** a client requests `GET /api/v1/events?limit=20&offset=0&year=2025&q=Lake`
- **THEN** the hub returns only matching Events for that page along with `total`, `limit`, `offset`, `years`, and a `cover_thumbnail_url` for each Event with an active cover item
