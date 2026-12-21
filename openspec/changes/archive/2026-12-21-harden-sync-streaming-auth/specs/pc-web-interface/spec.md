# pc-web-interface Delta Specification

## MODIFIED Requirements

### Requirement: Timeline browsing, search, and full-resolution lightbox
The PC web interface SHALL provide a thumbnail timeline grid ordered newest first, a Hybrid Smart Search bar supporting free-text queries plus clickable Person chips and date/media-type filters, and a full-resolution lightbox that streams originals on demand with Prev/Next/Esc keyboard navigation and touch swipe navigation across the active media list.

#### Scenario: Hybrid search displays parsed hints and matching grid
- **WHEN** the user enters "Sarah beach 2024" into the search bar
- **THEN** the interface shows the parsed Person and year filter chips alongside matching Media Item thumbnails ordered by relevance

#### Scenario: Lightbox streams full-resolution original on demand
- **WHEN** the user clicks a thumbnail in the timeline or search results
- **THEN** the lightbox opens and requests the full-resolution Media Item stream from the hub while displaying capture metadata and detected Persons

#### Scenario: Lightbox allows tagging an unclustered face directly
- **WHEN** the user views a photo in the lightbox and clicks an unnamed or unclustered detected face overlay to tag it as "Uncle Bob"
- **THEN** the hub saves the locked Person assignment and displays "Uncle Bob" on that photo

#### Scenario: Lightbox navigates between photos via keyboard, buttons, and swipe
- **WHEN** the user opens a photo in the lightbox from a multi-item grid and presses `ArrowRight`, clicks Next, swipes horizontally, or presses `Escape`
- **THEN** the lightbox advances or goes back through the active media list (without firing arrow navigation while typing in an input) and closes on `Escape`

### Requirement: People, Collections, Events, Sync, and Pairing views
The PC web interface SHALL include dedicated views to curate named Persons and unknown Face Clusters (with paginated Person photo inspection), manage manual Collections and Smart Collections, browse/filter/paginate and rename Events with cover previews, trigger routine incremental or full-reconcile sync while monitoring progress, and pair/unpair LAN browsers using `HttpOnly` cookies without appending tokens to media URLs.

#### Scenario: User names an unnamed Face Cluster in People view
- **WHEN** the user opens the People view, selects an unnamed Face Cluster, and saves the name "Leo"
- **THEN** the cluster moves to named Persons and "Leo" becomes selectable as a search filter chip

#### Scenario: User paginates Events and Person photos
- **WHEN** the user opens Events with more than one page of Events or clicks View photos on a Person with more than 60 photos
- **THEN** the interface loads one page at a time, lets the user filter Events by year or title, and appends subsequent items via Load more

#### Scenario: User generates and revokes a LAN pairing in Settings
- **WHEN** the user generates a pairing PIN in Settings and later revokes the paired device from the device list
- **THEN** the UI displays the 6-digit PIN and QR payload with expiry countdown, and removes active status immediately upon revocation

#### Scenario: Paired LAN browser operates without query tokens in URLs
- **WHEN** a LAN browser completes 6-digit PIN pairing and browses Timeline thumbnails or Lightbox originals
- **THEN** media URLs contain no `?token=` query parameter, authentication uses the `HttpOnly` cookie, and clicking Unpair calls `POST /api/v1/pairing/logout` and returns to the pairing gate
