# pc-web-interface Delta Specification

## MODIFIED Requirements

### Requirement: Timeline browsing, search, and full-resolution lightbox
The PC web interface SHALL provide a thumbnail timeline grid (sticky month/year headers in chronological mode), a Year quick-jump rail, infinite scroll with Load more fallback, an "On This Day" Memories strip, Hybrid Smart Search (Person, Tag, Place, date/type chips), inline Save as Smart Collection, and a Lightbox with streaming, Prev/Next/Esc/swipe navigation, prefetch, Download, face toggle, video face chips, Place badge, and Find similar.

#### Scenario: Hybrid search displays parsed hints and matching grid
- **WHEN** the user enters "Sarah beach 2024" into the search bar
- **THEN** the interface shows the parsed Person and year filter chips alongside matching Media Item thumbnails ordered by relevance

#### Scenario: Place search displays parsed Place chip and serializes into Smart Collection
- **WHEN** the user enters "Sarah Munich 2025" or selects a Place chip on the Timeline
- **THEN** the interface shows the parsed `Place:` chip alongside matching Media Item thumbnails and serializes `place:` when saving as a Smart Collection

#### Scenario: Chronological Timeline groups by sticky month headers with Year quick-jump
- **WHEN** the user views the Timeline without active semantic ranking and more than one year is returned by `/api/v1/media/years`
- **THEN** items are grouped under sticky month/year headers and clicking a year chip jumps directly to that year's `from`/`to` range

#### Scenario: On This Day Memories strip opens items in Lightbox
- **WHEN** `/api/v1/media/memories` returns prior-year items on the unfiltered Timeline
- **THEN** the Timeline displays a Memories strip labeled with capture years and clicking any item opens it in the Lightbox with Prev/Next/Arrow/Swipe navigation across the Memories strip

#### Scenario: Auto infinite scroll appends pages with Load more fallback
- **WHEN** `results.length < total` and the scroll sentinel intersects the viewport (or the user clicks Load more)
- **THEN** the Timeline fetches and appends the next page without duplicating concurrent requests

#### Scenario: Tag chips filter Timeline and clear cleanly
- **WHEN** active Proton tags exist and the user clicks a Tag chip such as "Favorites" or "Selfies"
- **THEN** the Timeline filters results using the selected `tag` query parameter, ignores stale earlier responses, and allows clearing selected tags with one click

#### Scenario: Save active Timeline filter as Smart Collection inline
- **WHEN** any search query or structured filter is active and the user clicks Save as Smart Collection
- **THEN** an inline form opens (without `window.prompt`) prefilled with a suggested name and generated `smart_query` including active text, Persons, Place, tags, `has:text`, `type:`, `from:`, and `to:` filters, creates the Smart Collection via `POST /api/v1/collections`, and displays a confirmation notice

#### Scenario: Lightbox streams full-resolution original on demand
- **WHEN** the user clicks a thumbnail in the timeline or search results
- **THEN** the lightbox opens and requests the full-resolution Media Item stream from the hub while displaying capture metadata and detected Persons

#### Scenario: Lightbox provides Download, face toggle, Place badge, video faces, and Find similar
- **WHEN** the user opens a photo or video in the Lightbox
- **THEN** the Lightbox exposes a Download link using `?download=1`, displays `place_label` when present, keeps face overlays/chips hidden by default with a Show/Hide toggle (rendering clickable chips for video face detections when shown), prefetches adjacent items, falls back to `?transcode=h264` if browser video playback fails on unsupported codecs, and loads visually similar thumbnails via Find similar

#### Scenario: Lightbox allows tagging an unclustered face directly
- **WHEN** the user views a photo in the lightbox and clicks an unnamed or unclustered detected face overlay to tag it as "Uncle Bob"
- **THEN** the hub saves the locked Person assignment and displays "Uncle Bob" on that photo

#### Scenario: Lightbox navigates between photos via keyboard, buttons, and swipe
- **WHEN** the user opens a photo in the lightbox from a multi-item grid and presses `ArrowRight`, clicks Next, swipes horizontally, or presses `Escape`
- **THEN** the lightbox advances or goes back through the active media list (without firing arrow navigation while typing in an input) and closes on `Escape`

### Requirement: People, Collections, Events, Sync, and Pairing views
The PC web interface SHALL include views to curate Persons and unnamed Face Clusters (with paginated photo inspection, Re-match faces, and cluster face inspector), manage manual and Smart Collections, browse/filter/paginate and rename Events with covers, trigger incremental sync, full reconcile, pending index/video-face backfill, and offline Places backfill, and pair/unpair LAN browsers using `HttpOnly` cookies without query tokens.

#### Scenario: User names an unnamed Face Cluster in People view
- **WHEN** the user opens the People view, selects an unnamed Face Cluster, and saves the name "Leo"
- **THEN** the cluster moves to named Persons and "Leo" becomes selectable as a search filter chip

#### Scenario: User triggers multi-prototype face re-matching in People view
- **WHEN** the user clicks Re-match faces in the People view header
- **THEN** the button disables with a "Re-matching..." label while `POST /api/v1/people/rematch` runs, displays a toast summary of matched faces and updated counts, and refreshes the People and unnamed clusters lists

#### Scenario: User paginates Events and Person photos
- **WHEN** the user opens Events with more than one page of Events or clicks View photos on a Person with more than 60 photos
- **THEN** the interface loads one page at a time, lets the user filter Events by year or title, and appends subsequent items via Load more

#### Scenario: User triggers offline Places backfill and pending indexing in Settings
- **WHEN** a loopback host user opens Settings and clicks Resolve places or Index pending
- **THEN** the UI calls `POST /api/v1/places/backfill` or `POST /api/v1/index/run`, disables controls while busy, shows summary feedback, and refreshes counts (while disabling both controls for paired LAN clients)

#### Scenario: User generates and revokes a LAN pairing in Settings
- **WHEN** the user generates a pairing PIN in Settings and later revokes the paired device from the device list
- **THEN** the UI displays the 6-digit PIN and QR payload with expiry countdown, and removes active status immediately upon revocation

#### Scenario: Paired LAN browser operates without query tokens in URLs
- **WHEN** a LAN browser completes 6-digit PIN pairing and browses Timeline thumbnails or Lightbox originals
- **THEN** media URLs contain no `?token=` query parameter, authentication uses the `HttpOnly` cookie, and clicking Unpair calls `POST /api/v1/pairing/logout` and returns to the pairing gate

## ADDED Requirements

### Requirement: Cluster face inspector and batch cherry-pick curation
The People view SHALL allow users to open any unnamed Face Cluster to inspect paginated face crops, select one or more individual faces via checkboxes, and apply batch Assign (to an existing or newly created Person), Split to new cluster, or Ignore actions.

#### Scenario: Cherry-pick mixed faces out of an unnamed cluster
- **WHEN** the user clicks Inspect faces on a mixed unnamed cluster, selects two specific face crops, and clicks Split to new cluster, Assign selected, Create & assign, or Ignore selected
- **THEN** the UI invokes the matching batch API endpoint, updates the cluster and People lists, displays a confirmation toast, and closes the inspector if the cluster is now empty
