# visual-indexing Specification

## Purpose

Generates local semantic visual embeddings and biometric face representations for synced Media Items without outbound data transfer, incrementally assigns known Persons, and clusters unknown faces while preserving manual edits.

## Requirements

### Requirement: Local semantic embedding generation
The system SHALL compute normalized semantic embeddings locally for synced photo thumbnails and, when `HUB_INDEX_VIDEO_THUMBNAILS` is enabled (default `true`), for video preview thumbnails without outbound data transfer. Videos MUST remain excluded from face detection, OCR, frame extraction, and audio indexing, and previously skipped videos with thumbnails MUST be picked up without bumping `index_model_version`.

#### Scenario: Photo receives local semantic vector
- **WHEN** a new photo Media Item thumbnail finishes syncing
- **THEN** the indexer computes and stores a normalized semantic vector locally without transmitting image bytes off-device

#### Scenario: Video indexed by thumbnail only
- **WHEN** a video Media Item with a synced preview thumbnail is processed with `HUB_INDEX_VIDEO_THUMBNAILS` enabled
- **THEN** the system computes and stores its semantic vector from the preview thumbnail, marks it `indexed` at the current model version, and does not run face detection, OCR, video-frame extraction, or audio indexing

#### Scenario: Video without thumbnail remains skipped or missing file fails cleanly
- **WHEN** a video Media Item has no `thumbnail_path` or its thumbnail file does not exist on disk
- **THEN** a video without `thumbnail_path` remains `skipped` and a video whose thumbnail file is missing on disk is marked `failed` so batch indexing does not loop indefinitely

#### Scenario: Previously skipped videos indexed without re-indexing photos
- **WHEN** previously synced videos are `skipped` with `thumbnail_path` set and already-indexed photos match the current `index_model_version`
- **THEN** running `POST /api/v1/index/run` indexes the pending video thumbnails without re-indexing the already-indexed photos

### Requirement: Local face detection and biometric extraction
The system SHALL run local face detection and biometric representation extraction on synced photo thumbnails, storing each Face Detection's bounding region and representation linked to its Media Item.

#### Scenario: Multiple faces extracted from group photo
- **WHEN** a synced photo thumbnail contains three visible faces
- **THEN** the system persists three Face Detection records, each storing its bounding region and biometric representation linked to that Media Item

#### Scenario: Photo with no faces completes cleanly
- **WHEN** a synced landscape photo contains zero detectable faces
- **THEN** the item is marked face-indexed with zero Face Detection records

### Requirement: Incremental assignment and background clustering
The system SHALL represent each named Person with up to `HUB_FACE_MAX_PROTOTYPES` (default `5`) diverse L2-normalized prototypes plus the mean centroid. Newly detected faces SHALL auto-assign when the max prototype cosine exceeds the threshold and clears the ambiguity margin over the second-best distinct Person. Remaining unassigned faces SHALL cluster in the background while preserving manual edits and ignores.

#### Scenario: High-confidence auto-assignment to named Person
- **WHEN** a new Face Detection closely matches a single named Person prototype above the confidence threshold and distinct-Person margin
- **THEN** the system links that Face Detection to the named Person automatically without modifying other clusters

#### Scenario: Margin checked against second-best distinct Person
- **WHEN** a Face Detection matches two prototypes belonging to the same Person closely while the next-best distinct Person scores below the ambiguity margin
- **THEN** the system assigns the Face Detection to that Person rather than treating its own sibling prototype as a competing Person

#### Scenario: Multi-prototype recovers diverse appearance without merging look-alikes
- **WHEN** a Person has both older and younger appearances represented as distinct prototypes and a new Face Detection matches one prototype above threshold and margin over all other Persons
- **THEN** the Face Detection is assigned to that Person even when similarity to the single overall mean centroid would have fallen below threshold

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
