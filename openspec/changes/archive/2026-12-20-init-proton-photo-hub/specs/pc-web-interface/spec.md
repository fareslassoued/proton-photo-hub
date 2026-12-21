# Spec Delta

## Purpose

Delivers a single-command local launcher and PC web interface for browsing the timeline, running Hybrid Smart Search, viewing full-resolution media, curating People and groupings, managing sync, and pairing LAN devices.

## ADDED Requirements

### Requirement: Single-command local startup
The system SHALL provide a single launcher command that starts the local hub, supervises the isolated Proton Connector child process, and serves the built PC web interface. Shutting down the launcher SHALL cleanly terminate all supervised child processes.

#### Scenario: Unified startup serves web UI and health endpoint
- **WHEN** the user runs the single launcher command
- **THEN** the hub starts the connector sidecar, serves the PC web interface on the configured port, and reports healthy status

#### Scenario: Graceful shutdown stops child processes
- **WHEN** the launcher receives an interrupt or terminate signal
- **THEN** both the hub and the supervised connector sidecar terminate cleanly without leaving orphaned processes

### Requirement: Timeline browsing, search, and full-resolution lightbox
The PC web interface SHALL provide a thumbnail timeline grid ordered newest first, a Hybrid Smart Search bar supporting free-text queries plus clickable Person chips and date/media-type filters, and a full-resolution lightbox that streams originals on demand.

#### Scenario: Hybrid search displays parsed hints and matching grid
- **WHEN** the user enters "Sarah beach 2024" into the search bar
- **THEN** the interface shows the parsed Person and year filter chips alongside matching Media Item thumbnails ordered by relevance

#### Scenario: Lightbox streams full-resolution original on demand
- **WHEN** the user clicks a thumbnail in the timeline or search results
- **THEN** the lightbox opens and requests the full-resolution Media Item stream from the hub while displaying capture metadata and detected Persons

#### Scenario: Lightbox allows tagging an unclustered face directly
- **WHEN** the user views a photo in the lightbox and clicks an unnamed or unclustered detected face overlay to tag it as "Uncle Bob"
- **THEN** the hub saves the locked Person assignment and displays "Uncle Bob" on that photo

### Requirement: People, Collections, Events, Sync, and Pairing views
The PC web interface SHALL include dedicated views to curate named Persons and unknown Face Clusters, manage manual Collections and Smart Collections, browse and rename Events, trigger Proton login and sync while monitoring progress, and generate or revoke LAN PIN/QR pairings.

#### Scenario: User names an unnamed Face Cluster in People view
- **WHEN** the user opens the People view, selects an unnamed Face Cluster, and saves the name "Leo"
- **THEN** the cluster moves to named Persons and "Leo" becomes selectable as a search filter chip

#### Scenario: User generates and revokes a LAN pairing in Settings
- **WHEN** the user generates a pairing PIN in Settings and later revokes the paired device from the device list
- **THEN** the UI displays the 6-digit PIN and QR payload with expiry countdown, and removes active status immediately upon revocation

### Requirement: Guided Quick Label onboarding flow
The People view SHALL display unnamed Face Clusters sorted largest first with cropped face previews and SHALL provide a guided Quick Label walkthrough stepping through unnamed clusters one by one with actions to Name, Merge into an existing Person, Ignore, or Skip.

#### Scenario: Quick Label steps through top unnamed clusters
- **WHEN** the user starts Quick Label in the People view after initial indexing
- **THEN** the interface presents the largest unnamed Face Cluster with sample face crops and advances to the next cluster after the user selects Name, Merge, Ignore, or Skip
