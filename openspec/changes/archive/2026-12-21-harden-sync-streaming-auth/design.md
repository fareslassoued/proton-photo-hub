# Design: Harden Sync, Streaming, LAN Auth, and Browsing Scale

## Context

Proton Photo Hub runs cleanly on a real ~18,800-item library (`1,055` Events, paired mobile over Tailscale). Milestone 1 hardens the core sync, media streaming, LAN authentication, and browsing scaling paths before open-source `v0.1.0` publication.

## Goals / Non-Goals

- **Goals**:
  - Cut routine 15-minute sync runs from full 18k-item walks down to 1–2 pages while preserving automatic full deletion & backdated-photo reconciliation every 24h (and on manual demand).
  - Serve cached originals with RFC 7233 HTTP `Range` (`206 Partial Content`) for smooth video seeking without delaying initial playback on uncached misses.
  - Eliminate `?token=` query-parameter leakage from URLs and logs using an `HttpOnly; SameSite=Lax` cookie for paired browsers while preserving `Authorization: Bearer` for native/API clients.
  - Scale Events browsing (server-side pagination + year/title filter + cover thumbnails), People photo inspection (`Load more`), and Lightbox browsing (`Prev`/`Next`/`Esc` + touch swipe).
- **Non-Goals**:
  - Multi-prototype face clustering or video thumbnail semantic indexing (Milestone 2).
  - Pre-caching full uncached videos before first playback on cache miss.
  - Repo license, CI workflows, or GitHub release packaging (Milestones 3–4).

## Decisions

### 1. Incremental Sync & Periodic Full Reconciliation
- **Schema migration `004_incremental_sync_reconcile`** (`services/hub/src/proton_photo_hub/db/schema.py`):
  - Execute DDL statements individually inside `Database.transaction()` (never `conn.executescript()`):
    1. `ALTER TABLE sync_state ADD COLUMN last_full_sync_at TEXT`
    2. `UPDATE sync_state SET last_full_sync_at = last_sync_at WHERE last_sync_at IS NOT NULL AND cursor IS NULL` (backfills already-synced databases so the first poll after upgrade is immediately incremental).
- **Config (`services/hub/src/proton_photo_hub/config.py`)**:
  - Add `sync_reconcile_interval_hours: int = Field(default=24, ge=1)`.
- **SyncEngine (`services/hub/src/proton_photo_hub/sync/engine.py`)**:
  - Extend `SyncResult` with `mode: Literal["incremental", "full"] = "full"` (and `SyncStateRecord` with `last_full_sync_at: str | None = None`).
  - `run_sync(self, *, on_page_synced=None, force_full: bool = False) -> SyncResult`:
    - Load `state = self._sync_repo.get_sync_state(source_key)`.
    - Determine `is_full = bool(force_full or state.cursor is not None or state.last_full_sync_at is None or (now - parsed(state.last_full_sync_at)) >= timedelta(hours=self.reconcile_interval_hours))`.
    - For each page from `self._source.sync_timeline(cursor=cursor, limit=self.page_size)`:
      - Track `page_new_count`: count items where `existing is None or existing.deleted_at is not None or not (existing.thumbnail_path and Path(existing.thumbnail_path).exists())`.
      - Reuse existing thumbnails and upsert page items as today.
      - If `not is_full and page.has_more and page_new_count == 0`: save `cursor = None` (preserving `last_full_sync_at`), return `SyncResult(status="completed", synced_count=synced_count, deleted_count=0, mode="incremental")`.
    - When a full walk reaches `not page.has_more`: reconcile deletions if `page.all_known_uids is not None`, persist `cursor = None` with `mark_full_sync=True` (updating both `last_sync_at` and `last_full_sync_at`), and return `SyncResult(..., mode="full")`.
  - **API (`api/routes/sync.py`, `api/context.py`)**:
    - `POST /api/v1/sync/run` accepts `full: bool = Query(default=False)` and forwards `force_full=full` into `ctx.run_sync_pipeline(index_limit=500, force_full=full)`.
    - `GET /api/v1/sync/status` includes `last_full_sync_at` and `reconcile_interval_hours`.
  - **Rejected alternative**: Passing all 18k+ local UIDs to the sidecar on every poll would couple the narrow `MediaSource` protocol to large payload diffs and bloat local/connector IPC.

### 2. HTTP `Range` (`206 Partial Content`) on Cached Originals
- **Cache helper (`services/hub/src/proton_photo_hub/sync/cache.py`)**:
  - Add `OriginalCacheService.get_cached_file_path(self, uid: str) -> Path | None`: checks active media + cache entry; if the file exists on disk, touches LRU `last_accessed_at` and returns the `Path`; if the file is missing on disk, removes the stale cache row and returns `None`.
- **Media route (`services/hub/src/proton_photo_hub/api/routes/media.py`)**:
  - Sanitize header filenames (`filename.replace('"', "_").replace("\r", "").replace("\n", "")`).
  - On cache HIT (`cached_path is not None`): return `FileResponse(cached_path, media_type=media_type, headers={"Content-Disposition": ..., "X-Cache-Status": "HIT"})`. Starlette `FileResponse` natively serves `Accept-Ranges: bytes`, `206 Partial Content`, `Content-Range`, `Content-Length`, and `416`.
  - On cache MISS: keep `StreamingResponse(_iter_chunks(), ...)` with `"X-Cache-Status": "MISS"` and `"Accept-Ranges": "none"`.
- **Rejected alternative**: Pre-downloading entire uncached videos before responding would stall initial playback on large files.

### 3. `HttpOnly` Cookie Auth & `?token=` Removal
- **Auth module (`services/hub/src/proton_photo_hub/api/auth.py`)**:
  - Define `PAIRING_COOKIE_NAME = "pph_pairing_token"`.
  - Add `_extract_token_with_source(request) -> tuple[str | None, Literal["bearer", "cookie"] | None]`:
    1. Check `Authorization: Bearer <token>` header first (`"bearer"`).
    2. Else check `request.cookies.get(PAIRING_COOKIE_NAME)` (`"cookie"`).
    3. Never inspect `request.query_params.get("token")`!
  - Add `_validate_cookie_csrf(request)` called only when `source == "cookie"` and `request.method.upper() not in {"GET", "HEAD", "OPTIONS"}`:
    - Reject (`403 Forbidden`) if `Sec-Fetch-Site` is `"cross-site"`.
    - Reject (`403 Forbidden`) if `Origin` header is present and its host+port (or hostname if default port) does not match the request `Host` header.
  - Both `require_hub_access` and `require_hub_media_access` delegate to `_verify_hub_access(request)` (Bearer or cookie; never `?token=`).
- **Pairing routes (`services/hub/src/proton_photo_hub/api/routes/pairing.py`)**:
  - `POST /api/v1/pairing/exchange`: accept `response: Response`; keep returning `{"token": issued.token, "device": ...}` AND call `response.set_cookie(key=PAIRING_COOKIE_NAME, value=issued.token, httponly=True, samesite="lax", secure=is_https, path="/", max_age=365 * 24 * 3600)` where `is_https` checks `request.url.scheme == "https"` or `x-forwarded-proto` == `"https"`.
  - `GET /api/v1/pairing/session`: open endpoint (no 401); returns:
    - Loopback (after `_validate_loopback_headers`): `{"authenticated": True, "mode": "loopback", "device": None}`.
    - Valid Bearer or cookie on LAN: `{"authenticated": True, "mode": "paired", "device": _serialize_device(device)}`.
    - Otherwise: `{"authenticated": False, "mode": "unauthenticated", "device": None}`.
  - `POST /api/v1/pairing/logout`: clears `PAIRING_COOKIE_NAME` cookie (`response.delete_cookie(PAIRING_COOKIE_NAME, path="/")`) and, if the caller presented a valid non-loopback Pairing Token (cookie or Bearer), revokes that device immediately via `pairing.revoke_device(device.id)`; returns `{"logged_out": True, "revoked_device_id": device.id | None}`.
- **Web client (`web/src/api/client.ts`, `web/src/App.tsx`)**:
  - Remove `PAIRING_TOKEN_KEY`, `localStorage` token reads/writes, `Authorization` header injection, and `?token=` URL decoration (`withMediaToken` removed or returns URL unchanged — remove `withMediaToken` and clean up `PairingGate.test.tsx`).
  - Pass `credentials: "same-origin"` in `requestJson` `fetch(...)`.
  - Add `getPairingSession()` (`GET /api/v1/pairing/session`) and `logoutPairing()` (`POST /api/v1/pairing/logout`).
  - `App.tsx` checks `getPairingSession()` on mount to set `paired` (`mode === "paired"`) and `needsPairing` (`!authenticated`) cleanly, keeps the `onAuthRequired` 401 listener for mid-session revocations, and calls `logoutPairing()` on **Unpair**.

### 4. Paginated Events API, Person View Photos Pagination & Lightbox Navigation
- **Backend Events (`db/models.py`, `db/repos/grouping.py`, `grouping/events.py`, `api/routes/events.py`)**:
  - Add `cover_uid: str | None = None` to `EventRecord`.
  - Add `GroupingRepository.list_events_page(*, limit=40, offset=0, year=None, query=None) -> tuple[list[EventRecord], int, list[int]]` using a `LEFT JOIN media_items m ON m.id = e.cover_media_id AND m.deleted_at IS NULL` to fetch `m.uid AS cover_uid` in one SQL query, filtering `CAST(strftime('%Y', e.start_at) AS INTEGER) = ?` for `year` and `LOWER(COALESCE(e.custom_title, e.title)) LIKE ? OR LOWER(e.title) LIKE ?` for `query`.
  - `GET /api/v1/events` accepts `limit: int = Query(default=40, ge=1, le=200)`, `offset: int = Query(default=0, ge=0)`, `year: int | None = Query(default=None, ge=1900, le=2200)`, `q: str | None = Query(default=None)` and returns `{"events": [...], "total": total, "limit": limit, "offset": offset, "years": years}` where each event includes `"cover_thumbnail_url": f"/api/v1/media/{e.cover_uid}/thumbnail" if e.cover_uid else None`.
- **Frontend**:
  - `EventsPage.tsx`: renders year `<select>`, title search `<input>`, Event cards with lazy cover thumbnail (`cover_thumbnail_url`), total count, and **Load more (`loaded / total`)** button.
  - `PeoplePage.tsx`: loads Person **View photos** with `limit: 60, offset: 0`, tracks `inspectTotal` and `inspectLoadingMore`, and renders **Load more (`loaded / total`)**.
  - `Lightbox.tsx`: accepts optional `items?: { uid: string }[]` and `onNavigate?: (uid: string) => void`; displays `← Prev` / `Next →` buttons and `N / M` counter in the header when `items.length > 1`; handles `Escape`, `ArrowLeft`, `ArrowRight` (ignoring arrow keys while focus is in `INPUT`/`TEXTAREA`/`SELECT`); handles horizontal touch swipe (`>= 50px` and `|dx| > |dy|`) on `.lightbox-stage`. Wired in `TimelinePage`, `PeoplePage`, `CollectionsPage`, and `EventsPage`.

## Risks / Trade-offs

- **Backdated uploads delayed up to 24h during routine incremental sync** → Mitigated by the automatic 24h full reconciliation cadence plus an explicit **Full reconcile** button in Settings (`POST /api/v1/sync/run?full=true`).
- **Paired LAN browsers must re-pair once after `?token=` removal** → Intentional security hardening; documented in release notes and surfaced immediately by the 6-digit PIN pairing gate.
- **Unauthenticated `GET /api/v1/pairing/session` on LAN** → Returns only `{"authenticated": false, "mode": "unauthenticated", "device": null}` when unauthenticated, leaking zero user data or device names.
- **Existing sync unit tests rely on 2-page fixtures running full walks back-to-back** → Explicitly updated to pass `force_full=True` where full walks are under test and add dedicated incremental early-stop tests.
