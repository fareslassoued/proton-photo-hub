# Flow State: v02-hub-places-video-perf

- change: v02-hub-places-video-perf
- mode: deep
- lens: grill-with-docs
- phase: implement
- gate: none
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
- Phase 1 OpenSpec artifacts authored and validated against locked shared API contract.
- Ready for Phase 2 implementation in isolated worktree.
