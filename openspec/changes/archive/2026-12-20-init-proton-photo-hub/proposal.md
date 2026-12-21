# Proposal

## Why

Proton Drive Photos uses zero-knowledge end-to-end encryption and provides no built-in face recognition, semantic search, or Google TV-friendly viewing experience. Running a private, thumbnails-first local AI hub on the user's PC makes the library searchable by scene, family member, and date while keeping Proton Drive as the read-only source of truth with minimal local disk usage.

## What Changes

- Establish the `proton-photo-hub` v1 local hub architecture isolating Proton Drive access behind a read-only connector alongside a local-folder development connector.
- Add resumable timeline synchronization with thumbnail-first storage, on-demand full-resolution streaming through a bounded local LRU cache, and soft-deletion reconciliation.
- Add local multimodal visual indexing for synced photos (and preview thumbnails for videos) plus local face detection, biometric extraction, incremental assignment to named Persons, and override-safe clustering of unknown faces.
- Add deterministic Hybrid Smart Search combining automatic Person-name and date-hint parsing with structured filters and semantic vector ranking.
- Add Person and Face Cluster curation, manual Collections, saved-query Smart Collections, and automatic time-gap Events with editable titles.
- Add loopback-friendly local access paired with revocable PIN/QR-issued Pairing Tokens over a clean versioned LAN API preparing for v2 Google TV and v3 smartphone clients.
- Add a single-command local launcher and PC web interface covering timeline browsing, search, lightbox viewing, curation, sync status, and LAN device pairing.

## Capabilities

### New Capabilities
- `media-sync`: Read-only timeline synchronization, thumbnail caching, on-demand full-resolution streaming with bounded LRU eviction, Proton browser/2FA authentication, local-folder development source, and soft-deletion reconciliation.
- `visual-indexing`: Local semantic embedding generation (photos; thumbnail-only for videos), local face detection and biometric extraction, incremental named-Person assignment, and override-safe background face clustering.
- `hybrid-search`: Deterministic query parsing for Person names and date hints combined with structured filters and semantic vector ranking over non-deleted Media Items.
- `people-and-grouping`: Person and Face Cluster curation (name, merge, split, reassign, ignore), manual Collections, saved-query Smart Collections, and automatic time-gap Events with editable titles.
- `lan-device-pairing`: Loopback host access without login and revocable PIN/QR-issued Pairing Tokens for non-loopback LAN clients.
- `pc-web-interface`: Single-command local startup and PC browser interface for timeline browsing, Hybrid Smart Search, full-resolution lightbox viewing, People/Collection/Event curation, sync controls, and LAN device pairing.

### Modified Capabilities

## Impact

- New greenfield repository layout: `services/hub/` (local hub core, indexing, search, API, launcher), `services/proton-connector/` (isolated read-only Proton Drive connector sidecar), and `web/` (PC browser interface).
- Local runtime dependencies: Python 3.12 with `uv`, Node.js 24, OS secret store for Proton sessions, and local disk storage under `data/` (gitignored) for metadata, vectors, thumbnails, and the bounded original-media LRU cache.
- Exposes a local versioned LAN HTTP API (`/api/v1/*`) designed for future v2 Google TV and v3 smartphone clients. No changes are made to Proton Drive contents.
