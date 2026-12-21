# Proton Photos Local AI Hub — Primary-Source Research

Date: 2026-12-20

## 1. Proton Drive & Photos Developer Tools

- **Developer portal**: [developer.proton.me](https://developer.proton.me) — official hub for Proton Drive SDK and Drive CLI documentation.
- **Official SDK & CLI repository**: [ProtonDriveApps/sdk](https://github.com/ProtonDriveApps/sdk) (MIT license).
  - TypeScript-first codebase (`client/js`), plus C#/.NET (`Proton.Sdk`, `Proton.Sdk.Drive`) and Swift/Kotlin bindings/references.
  - **No official Python SDK** is provided inside `ProtonDriveApps/sdk`.
- **Photos SDK surface (`ProtonDrivePhotosClient`)**:
  - `iterateTimeline()` — two-tier lightweight metadata loading for timeline enumeration without downloading full-resolution payloads.
  - `iterateThumbnails()` / `downloadThumbnail()` — fetch encrypted thumbnails independently of full originals.
  - Full file download, event polling, and album operations (list, create, update, delete, list album photos, add/remove photos).
- **Official `proton-drive` CLI**: [proton.me/download/drive/cli](https://proton.me/download/drive/cli) (also buildable from `sdk/cli` with Bun).
  - Prebuilt Linux variants: `linux/x64`, `linux/x64-baseline` (no AVX2), and `linux/arm64` (plus macOS and Windows).
  - Browser-based `proton-drive auth login` supports 2FA and headless servers; stores session tokens in OS keyring (`libsecret` on Linux) rather than accepting passwords on the CLI.
  - Supports `photo timeline`, `photo download` (with `-c/--conflict-strategy`), and `album` subcommands (`list`, `create`, `update`, `delete`, `photos`, `add-photo`, `remove-photo`) with `--json` output.
  - **Atomic execution only**: no built-in background continuous sync daemon (requires periodic polling or a TS SDK event watcher).
- **Caveats & constraints**:
  - SDK is explicitly marked work-in-progress and **not yet supported for third-party commercial production use**. Personal, non-commercial experimentation is allowed.
  - Requests must identify the client via `x-pm-appversion: external-drive-{name}@{semver}`.
  - Proton flags an upcoming **cryptographic model update** that may bring breaking SDK changes — isolate all Proton calls behind a dedicated connector/bridge adapter.
  - Proton Photos itself has **no built-in face recognition or semantic AI search** due to zero-knowledge end-to-end encryption.

## 2. Local AI Stack

### Semantic Multimodal Search — EmbeddingGemma 2
- **Model**: [`google/embeddinggemma-2`](https://huggingface.co/google/embeddinggemma-2) (Apache 2.0, built on Gemma 4 architecture; [Google Blog announcement](https://blog.google/) / [Google Developers Blog](https://developers.googleblog.com/)).
- **Footprint & modularity**: 740M total parameters with selectively loadable encoders:
  - `270M`: text & code only
  - `440M`: **text + vision** (sweet spot for photo-only v1)
  - `570M`: text + audio
  - `740M`: full multimodal (text, code, images, video, audio)
- **Unified space & MRL**: Maps text, code, images, video, and audio into a shared 768-dimensional vector space with an 8K token context window. Matryoshka Representation Learning (MRL) allows truncating vectors down to 512d, 256d (~95% retrieval quality retained on image/video/speech tasks), or 128d.
- **Local runtimes**:
  - Python: `transformers` and `sentence-transformers`
  - ONNX Runtime / Transformers.js: `onnx-community/embeddinggemma-2-ONNX`
  - `llama.cpp`: GGUF checkpoints (`ggml-org/embeddinggemma-2-GGUF` / `unsloth/embeddinggemma-2-GGUF`) + `mmproj` projection files
  - Ollama: local `/api/embed` endpoints (once updated for `gemma-embedding2` architecture)
  - LiteRT / MediaPipe: `litert-community/embeddinggemma-2-*-litert-lm` (mobile/on-device path for future smartphone client)
- **Alternative baseline**: **SigLIP 2** (`ViT-SO400M-16-SigLIP2-384` / `naflex` variants) remains a strong vision-language alternative for image-text search, though EmbeddingGemma 2 unifies photos, video, and audio in a single model with mobile-ready LiteRT exports.

### Family Member Identification — Face Pipeline
- General semantic embeddings (EmbeddingGemma 2, SigLIP 2, CLIP) capture macro-level scene content (*"kids playing on a beach"*), **not** fine-grained biometric identity (*"Sarah vs. Emma"*).
- Reliable family member queries (*"Sarah at the beach last summer"*) require a **two-stage local pipeline**:
  1. **Face pipeline**: **InsightFace** (`buffalo_l`: RetinaFace detection + ArcFace 512-dim biometric embeddings) → **HDBSCAN** clustering → one-time human labeling of family clusters.
  2. **Semantic + metadata pipeline**: **EmbeddingGemma 2** vectors + EXIF capture date/GPS (plus optional local OCR).
  3. **Hybrid query engine**: combines person filters, date/location metadata, and EmbeddingGemma 2 similarity search locally (e.g., SQLite + vector index).

## 3. Prior Art & Multi-Device Landscape

| Project | Stack & Approach | Strengths | Gaps vs. Goal |
|---|---|---|---|
| [`mmornati/proton-faces`](https://github.com/mmornati/proton-faces) | Docker Compose (`proton-bridge` + app), 512px WebP thumbnail cache + on-demand originals, ONNX `CLIP ViT-B-32`, `InsightFace buffalo_l`, `HDBSCAN`, SQLite | Proven read-only Proton Photos thumbnail-first architecture; local face + object search | Uses older CLIP rather than EmbeddingGemma 2; no Google TV client |
| [`gitakoos/proton-photos`](https://github.com/gitakoos/proton-photos) ([photosforproton.eu](https://www.photosforproton.eu)) | Unofficial GPL-3.0 Android & desktop client using `ProtonCore` + `GoOpenPGP`, local face/semantic/OCR search | Native mobile E2EE backup + on-device search | No Google TV client; separate mobile app architecture |
| Immich v3.x ([immich.app](https://immich.app)) | Self-hosted server (Postgres/VectorChord), SigLIP 2 smart search, PP-OCRv6 OCR, InsightFace + Cluster Groups, mobile apps, External Libraries | Mature UX + Google Play **Android TV / Google TV apps** (`Immich TV`, `Android TV Immich Client`) with D-pad navigation & folder browsing | Requires full local media mirroring via External Library rather than Proton-native thumbnails-first access |

### Google TV Constraints
- Google TV does not ship a remote-friendly web browser for photo gallery browsing.
- Practical TV paths for a custom hub:
  1. Dedicated lightweight **Android TV / Google TV app** (Jetpack Compose for TV or Flutter) talking to the local hub API with D-pad navigation, slideshows, and QR-code LAN pairing.
  2. **Google Cast / DLNA** casting path from PC Web UI or mobile.
  3. Optional future **Immich-compatible API adapter** if existing TV apps are desired without writing a custom TV UI.

## 4. Dev Environment Snapshot (2026-12-20)
- **OS / Kernel**: WSL2 Linux `x86_64` (`6.18.58.1-microsoft-standard-WSL2`)
- **CPU / Memory**: 4 vCPU (`11th Gen Intel(R) Core(TM) i7-11800H @ 2.30GHz`), `7.8 GiB` RAM exposed to WSL2
- **GPU**: None exposed inside sandbox (`nvidia-smi` unavailable)
- **Installed tools**: Node `v24.14.0`, Python `3.12.3`, `uv`, `openspec 2.1.1` (no `bun`, `docker`, `go`, or `cargo` detected inside sandbox)

## 5. Deep-Dive Technical Checks (Phase 1)

- **Proton thumbnail retrieval**: The `proton-drive` CLI `photo download` command downloads full originals only (`--skip-thumbnails` only applies to uploads). Thumbnails-first indexing therefore requires the TypeScript SDK (`ProtonDriveApps/sdk` `client/js` → `ProtonDrivePhotosClient.iterateTimeline` / `iterateThumbnails` / `downloadThumbnail`), requesting HD preview thumbnails (`Type2` with fallback to `Type1`) for better face detection on group shots.
- **Local vector store (`sqlite-vec`)**: At 50,000 vectors, exact brute-force SIMD KNN search in `sqlite-vec` runs in **5–15 ms** at 768-dim FLOAT32 (~180–210 MB DB file) and **1–5 ms** at 256-dim MRL FLOAT32 (~60–80 MB DB file), fitting cleanly in OS page cache without external vector DB services.
- **Modular EmbeddingGemma 2 ONNX / Python runtime**: `onnx-community/embeddinggemma-2-ONNX` and `google/embeddinggemma-2` support setting `audio_config = null` (or loading only text+vision) to skip the 300M audio encoder, with quantization options (`fp32`, `q8`, `q4`) and required task prefixes (e.g., `task: search result | query: ...`).
