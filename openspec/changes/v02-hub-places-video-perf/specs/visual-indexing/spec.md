# visual-indexing Delta Specification

## MODIFIED Requirements

### Requirement: Local semantic embedding generation
The system SHALL compute normalized semantic embeddings locally in batches (`HUB_INDEX_BATCH_SIZE`, default `8`) for photo thumbnails and, when `HUB_INDEX_VIDEO_THUMBNAILS` is `true`, video preview thumbnails with no outbound transfer. CUDA real inference SHALL use mixed precision (`bf16`/`fp16`) with per-item fallback. Videos MUST remain excluded from OCR, frame extraction, and audio indexing, keeping `index_model_version` unchanged.

#### Scenario: Photo receives local semantic vector
- **WHEN** a new photo Media Item thumbnail finishes syncing
- **THEN** the indexer computes and stores a normalized semantic vector locally without transmitting image bytes off-device

#### Scenario: Batch embedding isolates corrupt thumbnail
- **WHEN** a batch of thumbnails contains one unreadable or corrupt file
- **THEN** the hub marks only the corrupt item as `failed` and completes semantic indexing for all valid items in the batch

#### Scenario: Video indexed by thumbnail only
- **WHEN** a video Media Item with a synced preview thumbnail is processed with `HUB_INDEX_VIDEO_THUMBNAILS` enabled
- **THEN** the system computes and stores its semantic vector from the preview thumbnail, marks it `indexed` at the current model version, and does not run OCR, video-frame extraction, or audio indexing

#### Scenario: Video without thumbnail remains skipped or missing file fails cleanly
- **WHEN** a video Media Item has no `thumbnail_path` or its thumbnail file does not exist on disk
- **THEN** a video without `thumbnail_path` remains `skipped` and a video whose thumbnail file is missing on disk is marked `failed` so batch indexing does not loop indefinitely

#### Scenario: Previously skipped videos indexed without re-indexing photos
- **WHEN** previously synced videos are `skipped` with `thumbnail_path` set and already-indexed photos match the current `index_model_version`
- **THEN** running `POST /api/v1/index/run` indexes the pending video thumbnails without re-indexing the already-indexed photos

### Requirement: Local face detection and biometric extraction
The system SHALL run local face detection and biometric representation extraction on synced photo thumbnails and, when `HUB_DETECT_VIDEO_FACES` is enabled (default `true`), on synced video preview thumbnails, storing each Face Detection's bounding region and representation linked to its Media Item. Already-indexed videos with `video_faces_checked = 0` MUST be backfilled by running face detection only without re-computing their semantic vectors or re-indexing photos.

#### Scenario: Multiple faces extracted from group photo
- **WHEN** a synced photo thumbnail contains three visible faces
- **THEN** the system persists three Face Detection records, each storing its bounding region and biometric representation linked to that Media Item

#### Scenario: Video preview thumbnail receives face detections and marks checked
- **WHEN** a video Media Item with a cached preview thumbnail is processed with `HUB_DETECT_VIDEO_FACES` enabled
- **THEN** the system runs face detection on its preview thumbnail, persists any Face Detection records, and sets `video_faces_checked = 1` without downloading the full video

#### Scenario: Already-indexed videos backfilled without re-embedding
- **WHEN** a video is already `indexed` at the current `index_model_version` with `video_faces_checked = 0` and `HUB_DETECT_VIDEO_FACES` is enabled
- **THEN** `POST /api/v1/index/run` runs face detection on its thumbnail and sets `video_faces_checked = 1` without calling `embed_image` / `embed_images` on that video or re-indexing photos

#### Scenario: Video face detection can be disabled
- **WHEN** `HUB_DETECT_VIDEO_FACES` is `false`
- **THEN** videos are not face-scanned and retain `video_faces_checked = 0` so enabling the flag later backfills them

#### Scenario: Photo with no faces completes cleanly
- **WHEN** a synced landscape photo contains zero detectable faces
- **THEN** the item is marked face-indexed with zero Face Detection records
