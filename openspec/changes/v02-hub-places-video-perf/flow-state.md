# Flow State: v02-hub-places-video-perf

- change: v02-hub-places-video-perf
- mode: deep
- lens: grill-with-docs
- phase: archive
- gate: awaiting-archive-approval
- pr: https://github.com/fareslassoued/proton-photo-hub/pull/7
- owner: opencode-go/deepseek-v4.1-flash
- variant: high
- base_branch: feat/v0.2-daily-driver
- boundary: services/hub/** and openspec/changes/v02-hub-places-video-perf/** ONLY
- parallel_peer: v02-web-daily-driver-ux (web/** ONLY)

## Decisions
- Offline GPS Places uses `reverse-geocode` PyPI KDTree (zero network calls); null-island `(0,0)` & invalid coords marked `place_resolved=1` with `NULL` place columns.
- Event auto-generated titles prepend dominant place while always preserving `custom_title`.
- Video face detection runs on cached preview thumbnails only (`HUB_DETECT_VIDEO_FACES=true`) without re-embedding already-indexed videos or bumping `index_model_version`.
- Batched GPU embeddings use `HUB_INDEX_BATCH_SIZE=8` with CUDA `bf16`/`fp16` autocast and per-item corrupt fallback.
- Root doc updates (`README.md`, `NOTICE`, `.env.example`, `CHANGELOG.md`) are deferred to Wave 2 after both parallel tracks merge.

## Handoff
- Phase 2 implemented on `t3/hub-places-video-perf`; merged onto `feat/v0.2-daily-driver`.
- Phase 3 review remediation complete (Spec Compliance + Standards findings):
  - `GET /api/v1/media/memories` defaults omitted `month`/`day` to today (UTC); `list_memories` unions leap/non-leap anchors for `window_days`.
  - Place search matches every comma-separated component across city/region/country (supports `place="City, Country"`).
  - Cluster curation integrity: `assign_detections` / retroactive batch assignment detach `cluster_id`, `list_cluster_faces` filters visible active faces, cluster-wide name/merge/ignore never overwrite assigned or ignored faces, and stale representatives fall back to an active face.
  - Batched `embed_images()` uses SentenceTransformer `encode([{"image": img}, ...], batch_size=N)` for padded per-image batches with CUDA autocast; fallback isolates corrupt items; GPU parity verified (`min_cos=0.99914`, `mean_cos=0.99986` on cached EmbeddingGemma 2).
  - `OfflinePlaceResolver` serialized with `RLock`; `run_sync_pipeline` avoids duplicate Event refresh; stray test call removed.
- Verified: `uv run --directory services/hub ruff check src tests` (all checks passed), `uv run --directory services/hub pytest` (92 passed), `openspec validate v02-hub-places-video-perf --strict --no-interactive` (valid).
- Proton connector built locally (gitignored) for `test_launcher.py`; no connector files committed.
- `index_model_version` unchanged; DDL executed statement-by-statement inside `Database.transaction()`; `/media/years` and `/media/memories` registered before `/media/{uid}`.
- Wave 2 root docs (`README.md`, `NOTICE`, `.env.example`, `compose.yaml`, `CHANGELOG.md`) updated.
- Full `"City, Country"` place label polish: `list_known_place_names()` now includes formatted place labels so natural-language queries match `"City, Country"` cleanly.
