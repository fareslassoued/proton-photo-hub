# visual-indexing Delta Specification

## MODIFIED Requirements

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
