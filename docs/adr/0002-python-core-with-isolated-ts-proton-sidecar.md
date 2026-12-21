---
status: accepted
---

# Python FastAPI core with isolated TypeScript Proton connector sidecar

Thumbnails-first indexing requires Proton's official TypeScript SDK (`ProtonDrivePhotosClient.iterateThumbnails`), whereas `InsightFace`, `HDBSCAN`, and `EmbeddingGemma 2` are first-class in Python and `sqlite-vec` handles 50,000 768-dim vectors in 5–15 ms inside a single SQLite file. We will build the hub around a Python FastAPI core that owns the AI pipeline, hybrid search, LAN REST API, and single-writer SQLite/`sqlite-vec` database, while isolating all Proton SDK calls inside a small Node.js/TypeScript sidecar alongside a Vite/React TypeScript Web UI. This avoids cross-process tensor serialization and SQLite write-lock contention while quarantining Proton's work-in-progress SDK behind a narrow replaceable boundary.

## Considered Options

- **TypeScript/Node core + Python AI worker sidecar**: Keeps the web stack and Proton SDK in one process, but requires sending image/face payloads across IPC to Python and coordinating writes back to SQLite.
- **Single-language TypeScript/Node only**: Avoids Python, but requires re-implementing RetinaFace preprocessing, 5-point affine face alignment, ArcFace, and HDBSCAN clustering in Node with high accuracy risk.

## Consequences

- Running the hub locally requires both Python 3.12 (`uv`) and Node 24; a single local supervisor/launcher will manage the sidecar lifecycle.
- A local-folder connector adapter implementing the same narrow interface enables full offline development and testing without live Proton credentials.
