# Spec Delta

## Purpose

Enables users to curate detected Persons and Face Clusters, organize Media Items into manual or dynamic Smart Collections locally without altering Proton Drive, and browse automatically grouped Events.

## ADDED Requirements

### Requirement: Person and Face Cluster curation
The system SHALL allow users to name a Face Cluster as a Person, merge Face Clusters or Persons, split selected Face Detections into a new cluster, reassign a Face Detection to another Person, and ignore a Face Cluster. All manual edits MUST persist across subsequent syncs and clustering passes.

#### Scenario: Name cluster and merge duplicate Person
- **WHEN** a user names a Face Cluster "Leo" and merges a second cluster into "Leo"
- **THEN** all Face Detections from both clusters belong to "Leo", the merged cluster is retired, and "Leo" immediately becomes searchable by name

#### Scenario: Split misgrouped face and lock override
- **WHEN** a user splits one Face Detection out of a Person and reassigns it to "Sarah"
- **THEN** that Face Detection is locked to "Sarah" and subsequent background clustering runs do not move it back

#### Scenario: Ignored cluster stays hidden
- **WHEN** a user marks a background Face Cluster as ignored
- **THEN** that cluster is hidden from the default People view and its Face Detections are excluded from future auto-clustering

### Requirement: Manual and Smart Collections
The system SHALL provide create, read, update, and delete operations for local manual Collections and saved-query Smart Collections without writing changes back to Proton Drive. Smart Collection membership MUST reflect current Media Items and Person assignments dynamically.

#### Scenario: Manual Collection membership updates locally
- **WHEN** a user creates a manual Collection and adds or removes Media Items
- **THEN** the hub persists the membership locally while leaving Proton Drive unchanged

#### Scenario: Smart Collection updates dynamically after naming
- **WHEN** a Smart Collection saves query "Leo park" and a new photo of "Leo" in a park is later synced and indexed
- **THEN** opening that Smart Collection includes the newly indexed photo without manual curation

### Requirement: Automatic time-gap Event grouping
The system SHALL automatically group non-deleted Media Items into Events ordered by capture time, starting a new Event whenever consecutive items are separated by more than the configured time gap (default 12 hours) and keeping groups meeting the minimum item count (default 3). User-edited Event titles MUST survive refreshes.

#### Scenario: Capture-time gap forms distinct Events
- **WHEN** four photos are captured within 3 hours on Friday and three photos are captured 18 hours later on Saturday
- **THEN** the system produces two distinct Events covering Friday and Saturday respectively

#### Scenario: Custom Event title preserved on refresh
- **WHEN** a user renames an Event to "Lake Weekend" and new sync data triggers an Event refresh
- **THEN** the matching Event retains the title "Lake Weekend" rather than reverting to a generated date title

### Requirement: Initial cluster discovery and direct face tagging
The system SHALL list unnamed Face Clusters ordered by Face Detection count descending and provide cropped face preview images for each Person, Face Cluster, and Face Detection. Users SHALL also be able to tag any unclustered Face Detection directly as a new or existing Person, locking that assignment.

#### Scenario: Largest unnamed clusters surface first for onboarding
- **WHEN** initial clustering produces unnamed Face Clusters of sizes 5, 42, and 18
- **THEN** the People listing returns the unnamed clusters in descending order (42, 18, 5) along with representative cropped face previews

#### Scenario: Tagging an unclustered face creates a searchable Person
- **WHEN** a relative appears in only two photos (unclustered) and the user tags their Face Detection as "Uncle Bob"
- **THEN** a locked Person "Uncle Bob" is created, retroactive matching evaluates any remaining unclustered faces, and "Uncle Bob" becomes searchable
