---
status: accepted
---

# Proton-native thumbnails-first local AI hub

Proton Drive Photos uses zero-knowledge end-to-end encryption and offers no built-in face recognition or semantic AI search, while its official TypeScript SDK and CLI remain marked work-in-progress with an upcoming cryptographic model update. We will build a custom Proton-native Local AI Hub that isolates Proton behind a read-only TypeScript connector, caches thumbnails and local indexes (EmbeddingGemma 2 + InsightFace) on disk, and streams full-resolution originals on demand. This keeps Proton Drive as the single source of truth with minimal local storage, shields the rest of the system from breaking SDK changes, and enables unified multimodal and family-member search without duplicating a full media archive.

## Considered Options

- **Proton-to-Immich full mirror bridge**: Gives immediate PC, mobile, and Google TV apps via Immich, but requires duplicating the entire encrypted media library locally and relies on Immich's built-in ML stack instead of EmbeddingGemma 2.
- **Fork `mmornati/proton-faces`**: Reuses an existing read-only Docker thumbnail bridge, but is tied to CLIP ViT-B-32 and lacks a clear local hub API designed for future Google TV and mobile clients.

## Consequences

- Full-resolution photo and video viewing on PC, Google TV, and smartphone streams on demand through the local hub (with optional bounded caching later).
- Because Google TV lacks a remote-friendly web browser, a dedicated Android TV client, Cast/DLNA path, or API adapter will be required when adding TV support.
