# Spec Delta

## Purpose

Generates local semantic visual embeddings and biometric face representations for synced Media Items without outbound data transfer, incrementally assigns known Persons, and clusters unknown faces while preserving manual edits.

## ADDED Requirements

### Requirement: Local semantic embedding generation
The system SHALL compute a fixed-length normalized semantic embedding locally for each synced photo thumbnail with zero outbound image or query transmission. Video Media Items SHALL be tracked by their preview thumbnail only and excluded from video-frame or audio indexing in v1.

#### Scenario: Photo receives local semantic vector
- **WHEN** a new photo Media Item thumbnail finishes syncing
- **THEN** the indexer computes and stores a normalized semantic vector locally without transmitting image bytes off-device

#### Scenario: Video indexed by thumbnail only
- **WHEN** a video Media Item is synced in v1
- **THEN** the system stores its metadata and preview thumbnail for browsing and does not run video-frame or audio indexing

### Requirement: Local face detection and biometric extraction
The system SHALL run local face detection and biometric representation extraction on synced photo thumbnails, storing each Face Detection's bounding region and representation linked to its Media Item.

#### Scenario: Multiple faces extracted from group photo
- **WHEN** a synced photo thumbnail contains three visible faces
- **THEN** the system persists three Face Detection records, each storing its bounding region and biometric representation linked to that Media Item

#### Scenario: Photo with no faces completes cleanly
- **WHEN** a synced landscape photo contains zero detectable faces
- **THEN** the item is marked face-indexed with zero Face Detection records

### Requirement: Incremental assignment and background clustering
The system SHALL automatically assign newly detected faces to an existing named Person when similarity exceeds the configured high-confidence threshold and ambiguity margin. Remaining unassigned faces SHALL be clustered in the background while preserving manual merges, splits, reassignments, and ignores.

#### Scenario: High-confidence auto-assignment to named Person
- **WHEN** a new Face Detection closely matches a single named Person above the confidence threshold and margin
- **THEN** the system links that Face Detection to the named Person automatically without modifying other clusters

#### Scenario: Background clustering preserves manual overrides
- **WHEN** background clustering executes on newly pooled unassigned Face Detections
- **THEN** manually locked assignments and ignored Face Clusters remain unchanged

### Requirement: Indexing resilience and re-index safety
The system SHALL process visual indexing in asynchronous resumable batches so already-indexed Media Items remain searchable while indexing progresses. A corrupt or unreadable thumbnail MUST be recorded as failed without blocking subsequent Media Items.

#### Scenario: Corrupt thumbnail isolated from batch
- **WHEN** one synced Media Item has a corrupted thumbnail file during an indexing batch
- **THEN** the system marks that Media Item as failed with an error reason and continues indexing the remaining valid items

#### Scenario: Resumed batch skips completed items
- **WHEN** the hub restarts after indexing stops midway through a library sync
- **THEN** indexing resumes with pending items and skips Media Items already indexed at the current model version

### Requirement: Retroactive matching after Person creation or update
Whenever a Face Cluster is named or a Face Detection is manually assigned to a Person, the system SHALL recompute that Person's biometric representation and retroactively scan remaining unassigned, non-locked, non-ignored Face Detections, auto-assigning matches that exceed the confidence threshold and ambiguity margin.

#### Scenario: Naming a cluster pulls in unclustered noise faces
- **WHEN** a user names a Face Cluster "Leo" and two unclustered Face Detections match "Leo" above the confidence threshold and margin
- **THEN** those unclustered Face Detections are automatically linked to "Leo"

#### Scenario: Retroactive scan respects manual overrides
- **WHEN** retroactive matching runs after naming a new Person
- **THEN** previously locked assignments and ignored Face Clusters remain unchanged
