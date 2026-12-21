# pc-web-interface Specification

## Purpose

Delivers a single-command local launcher and PC web interface for browsing the timeline, running Hybrid Smart Search, viewing full-resolution media, curating People and groupings, managing sync, and pairing LAN devices.

## Requirements

### Requirement: Single-command local startup
The system SHALL provide a single launcher command that starts the local hub, supervises the isolated Proton Connector child process, and serves the built PC web interface. Shutting down the launcher SHALL cleanly terminate all supervised child processes.

#### Scenario: Unified startup serves web UI and health endpoint
- **WHEN** the user runs the single launcher command
- **THEN** the hub starts the connector sidecar, serves the PC web interface on the configured port, and reports healthy status

#### Scenario: Graceful shutdown stops child processes
- **WHEN** the launcher receives an interrupt or terminate signal
- **THEN** both the hub and the supervised connector sidecar terminate cleanly without leaving orphaned processes

### Requirement: Timeline browsing, search, and full-resolution lightbox
The PC web interface SHALL provide a thumbnail timeline grid ordered newest first, a Hybrid Smart Search bar supporting free-text queries plus clickable Person chips, Proton Tag chips, and date/media-type filters, an inline 1-click Save as Smart Collection control when any query or filter is active, and a full-resolution lightbox that streams originals on demand with Prev/Next/Esc keyboard navigation and touch swipe navigation across the active media list.

#### Scenario: Hybrid search displays parsed hints and matching grid
- **WHEN** the user enters "Sarah beach 2024" into the search bar
- **THEN** the interface shows the parsed Person and year filter chips alongside matching Media Item thumbnails ordered by relevance

#### Scenario: Tag chips filter Timeline and clear cleanly
- **WHEN** active Proton tags exist and the user clicks a Tag chip such as "Favorites" or "Selfies"
- **THEN** the Timeline filters results using the selected `tag` query parameter, ignores stale earlier responses, and allows clearing selected tags with one click

#### Scenario: Save active Timeline filter as Smart Collection inline
- **WHEN** any search query or structured filter is active and the user clicks Save as Smart Collection
- **THEN** an inline form opens (without `window.prompt`) prefilled with a suggested name and generated `smart_query` including active text, Persons, tags, `has:text`, `type:`, `from:`, and `to:` filters, creates the Smart Collection via `POST /api/v1/collections`, and displays a confirmation notice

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
The PC web interface SHALL include dedicated views to curate named Persons and unknown Face Clusters (with paginated Person photo inspection and an on-demand Re-match faces button), manage manual Collections and Smart Collections, browse/filter/paginate and rename Events with cover previews, trigger routine incremental or full-reconcile sync while monitoring progress, and pair/unpair LAN browsers using `HttpOnly` cookies without appending tokens to media URLs.

#### Scenario: User names an unnamed Face Cluster in People view
- **WHEN** the user opens the People view, selects an unnamed Face Cluster, and saves the name "Leo"
- **THEN** the cluster moves to named Persons and "Leo" becomes selectable as a search filter chip

#### Scenario: User triggers multi-prototype face re-matching in People view
- **WHEN** the user clicks Re-match faces in the People view header
- **THEN** the button disables with a "Re-matching..." label while `POST /api/v1/people/rematch` runs, displays a toast summary of matched faces and updated counts, and refreshes the People and unnamed clusters lists

#### Scenario: User paginates Events and Person photos
- **WHEN** the user opens Events with more than one page of Events or clicks View photos on a Person with more than 60 photos
- **THEN** the interface loads one page at a time, lets the user filter Events by year or title, and appends subsequent items via Load more

#### Scenario: User generates and revokes a LAN pairing in Settings
- **WHEN** the user generates a pairing PIN in Settings and later revokes the paired device from the device list
- **THEN** the UI displays the 6-digit PIN and QR payload with expiry countdown, and removes active status immediately upon revocation

#### Scenario: Paired LAN browser operates without query tokens in URLs
- **WHEN** a LAN browser completes 6-digit PIN pairing and browses Timeline thumbnails or Lightbox originals
- **THEN** media URLs contain no `?token=` query parameter, authentication uses the `HttpOnly` cookie, and clicking Unpair calls `POST /api/v1/pairing/logout` and returns to the pairing gate

### Requirement: Guided Quick Label onboarding flow
The People view SHALL display unnamed Face Clusters sorted largest first with cropped face previews and SHALL provide a guided Quick Label walkthrough stepping through unnamed clusters one by one with actions to Name, Merge into an existing Person, Ignore, or Skip.

#### Scenario: Quick Label steps through top unnamed clusters
- **WHEN** the user starts Quick Label in the People view after initial indexing
- **THEN** the interface presents the largest unnamed Face Cluster with sample face crops and advances to the next cluster after the user selects Name, Merge, Ignore, or Skip
