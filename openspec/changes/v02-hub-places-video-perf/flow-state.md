# Flow State: v02-hub-places-video-perf

- change: v02-hub-places-video-perf
- mode: deep
- lens: grill-with-docs
- phase: review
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
- Phase 2 implemented on `t3/hub-places-video-perf`; ready for Phase 3 review.
- Verified: `uv sync --directory services/hub --python 3.12` (synced `reverse-geocode>=1.6`), `uv run --directory services/hub ruff check src tests` (all checks passed), `uv run --directory services/hub pytest` (91 passed, zero warnings), `openspec validate v02-hub-places-video-perf --strict --no-interactive` (valid).
- Proton connector built locally (gitignored) for `test_launcher.py`; no connector files committed.
- `index_model_version` unchanged; DDL executed statement-by-statement inside `Database.transaction()`; `/media/years` and `/media/memories` registered before `/media/{uid}`.
