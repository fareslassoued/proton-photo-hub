# Proton Photo Hub — Agent Guide

## Context pointers
- Domain vocabulary (authoritative): `CONTEXT.md` — read before naming APIs, DB tables, or UI copy.
- Architecture decisions: `docs/adr/0001-proton-native-thumbnails-first-local-hub.md`, `docs/adr/0002-python-core-with-isolated-ts-proton-sidecar.md` — read before changing storage, streaming, or process boundaries.
- Active specifications: `openspec/specs/` — read the matching capability spec before changing sync, indexing, search, grouping, pairing, or Web UI behavior.

## Repo gotchas
- **Proton SDK on Node 24**: Keep `@protontech/drive-sdk` (`0.25.0`) and `@protontech/crypto` (`2.2.0`) pinned to exact versions and load them lazily through `registerProtonSdkHooks()` in `services/proton-connector/src/sdkLoader.ts` (they ship extensionless ESM, unattributed JSON, and raw `.ts` under `node_modules`). Use the hyphen-free `x-pm-appversion` header `external-drive-protonphotohub@0.1.0`; hyphens inside the app section trigger Proton HTTP 400 code `2064` (`Invalid section name`).
- **Proton file sizes**: Read clear-text size from `downloader.getClaimedSizeInBytes()` or `node.activeRevision.claimedSize` (or omit `Content-Length`); `node.totalStorageSize` is encrypted server size.
- **Hub Python env & SQLite**: Run `uv sync --directory services/hub --python 3.12` (system default Python may be 3.14). Execute DDL statements individually inside `Database.transaction()`; `conn.executescript()` issues an implicit `COMMIT` that breaks active transactions.
- **WSL2 CUDA driver shadowing**: WSL2 hosts with conflicting system `libnvidia-ptxjitcompiler.so.1` need `_preload_wsl_cuda_libs()` in `services/hub/src/proton_photo_hub/ml/embeddings.py` before importing `torch` so PyTorch binds WSL2's driver libraries instead of segfaulting.
- **Face clustering & re-indexing**: Configure `sklearn.cluster.HDBSCAN` with `allow_single_cluster=True` plus a centroid cosine coherence check. On model-version re-index, update matched `manual_lock=1` and `ignored=1` detections in place so user overrides survive.
- **Web Vite/Vitest configs**: Keep `web/vite.config.ts` and `web/vitest.config.ts` separate (with `"include": ["src"]` in `web/tsconfig.json`) to avoid Vite 6 / Vitest 2 `tsc --noEmit` type conflicts.
- **Hub CLI CWD (`--project` vs `--directory`)**: Use `uv run --project services/hub proton-photo-hub serve` from repo root so repo-root `.env` and relative paths resolve against the repo root; keep `uv run --directory services/hub` for `pytest`/`ruff` (so `testpaths = ["tests"]` resolves) and for existing dev setups storing data under `services/hub/data/`.
- **Loopback & reverse-proxy boundary**: `services/hub/src/proton_photo_hub/api/auth.py` trusts only direct TCP socket peer `127.0.0.1`/`::1` as loopback and validates `Origin` against `Host` (not `X-Forwarded-Host`), so localhost proxies (such as `tailscale serve` pointing at `127.0.0.1:8787`) conflict with Pairing Token / CSRF auth; remote access should bind over a non-loopback peer (e.g. Tailscale WireGuard interface) or use a non-loopback TLS proxy that preserves `Host` and sends `X-Forwarded-Proto: https`.
