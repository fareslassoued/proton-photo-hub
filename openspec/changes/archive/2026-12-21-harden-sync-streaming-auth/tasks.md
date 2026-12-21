# Tasks: Harden Sync, Streaming, LAN Auth, and Browsing Scale

## 1. Schema Migration & Incremental Sync Engine
- [x] 1.1 Add `sync_reconcile_interval_hours: int = Field(default=24, ge=1)` in `services/hub/src/proton_photo_hub/config.py` and verify default + validation in `services/hub/tests/test_config.py`.
- [x] 1.2 Add migration `004_incremental_sync_reconcile` in `services/hub/src/proton_photo_hub/db/schema.py` (individual DDL statements inside transaction: add `last_full_sync_at TEXT` to `sync_state` and backfill completed sync rows where `last_sync_at IS NOT NULL AND cursor IS NULL`); update `services/hub/tests/test_db_schema.py` migration count assertion to `4` and verify column existence.
- [x] 1.3 Extend `SyncStateRecord` (`last_full_sync_at: str | None = None`) in `services/hub/src/proton_photo_hub/db/models.py` and `SyncAndCacheRepository.save_cursor(..., mark_full_sync: bool = False)` in `services/hub/src/proton_photo_hub/db/repos/sync_cache.py` so routine cursor updates preserve `last_full_sync_at` while full completions update it.
- [x] 1.4 Implement early-stop incremental sync vs. full reconciliation in `SyncEngine` (`services/hub/src/proton_photo_hub/sync/engine.py`) with `reconcile_interval_hours`, `force_full: bool = False`, and `SyncResult.mode` (`"incremental" | "full"`), ensuring interrupted non-null cursors always finish full walks; wire `force_full` through `HubContext.run_sync_pipeline` (`api/context.py`) and `POST /api/v1/sync/run?full=true` + `GET /api/v1/sync/status` (`api/routes/sync.py`).
- [x] 1.5 Update `services/hub/tests/test_sync_engine.py` and `services/hub/tests/test_sync_reconciliation.py` to cover early-stop incremental sync, 24h auto-reconcile, `force_full=True`, interrupted cursor resumption, and deletion reconciliation.

## 2. HTTP Range (`206 Partial Content`) Original Streaming
- [x] 2.1 Add `OriginalCacheService.get_cached_file_path(uid)` in `services/hub/src/proton_photo_hub/sync/cache.py` (touching LRU timestamp on hit and pruning stale DB rows if the file is missing on disk).
- [x] 2.2 Update `get_media_original` in `services/hub/src/proton_photo_hub/api/routes/media.py` to return `FileResponse` on cache HIT (with sanitized `Content-Disposition` and `X-Cache-Status: HIT`) and `StreamingResponse` on cache MISS (with `X-Cache-Status: MISS` and `Accept-Ranges: none`).
- [x] 2.3 Add tests in `services/hub/tests/test_api_routes.py` verifying `X-Cache-Status: MISS` + `Accept-Ranges: none` on first fetch and `206 Partial Content` + `Content-Range` + `Accept-Ranges: bytes` + `X-Cache-Status: HIT` on subsequent `Range: bytes=0-15` requests.

## 3. HttpOnly Cookie Auth, CSRF Guard & `?token=` Removal
- [x] 3.1 Update `services/hub/src/proton_photo_hub/api/auth.py` to add `PAIRING_COOKIE_NAME = "pph_pairing_token"`, accept `Authorization: Bearer` or `HttpOnly` cookie, completely remove `?token=` query-parameter auth, and reject cross-site cookie mutations (`Sec-Fetch-Site: cross-site` or mismatched `Origin` host vs `Host`).
- [x] 3.2 Update `services/hub/src/proton_photo_hub/api/routes/pairing.py` so `POST /api/v1/pairing/exchange` sets the `HttpOnly; SameSite=Lax; Path=/` cookie (`Secure` on HTTPS), add `GET /api/v1/pairing/session`, and add `POST /api/v1/pairing/logout` (clearing cookie and revoking active paired device if authenticated).
- [x] 3.3 Expand `services/hub/tests/test_api_auth.py` to verify cookie issuance & authenticated media/API access, `?token=` rejection (`401`), cross-site cookie mutation rejection (`403`), `/pairing/session` across loopback/paired/unauthenticated states, and `/pairing/logout` cookie clearing + immediate token revocation.

## 4. Server-Side Paginated & Filterable Events API
- [x] 4.1 Add `cover_uid: str | None = None` to `EventRecord` (`db/models.py`), add `GroupingRepository.list_events_page(limit, offset, year, query)` with `LEFT JOIN media_items` and available `years` query (`db/repos/grouping.py`), and expose via `EventService` (`grouping/events.py`).
- [x] 4.2 Update `GET /api/v1/events` in `services/hub/src/proton_photo_hub/api/routes/events.py` to accept `limit`, `offset`, `year`, `q` and return `{events, total, limit, offset, years}` with `cover_thumbnail_url` per Event.
- [x] 4.3 Add tests in `services/hub/tests/test_grouping.py` and `services/hub/tests/test_api_routes.py` covering Event pagination, year/title filtering, `years`, and `cover_thumbnail_url`.

## 5. Web UI Updates (Cookie Auth, Events/People Pagination, Lightbox Nav, Settings Full Reconcile)
- [x] 5.1 Update `web/src/api/client.ts` and `web/src/App.tsx`: remove `localStorage` pairing token storage and `?token=` URL decoration, use `credentials: "same-origin"`, wire `getPairingSession()` + `logoutPairing()`, add `runSync({ full })`, `SyncStatus.last_full_sync_at` / `reconcile_interval_hours`, and paginated `listEvents({ limit, offset, year, q })` with `cover_thumbnail_url`.
- [x] 5.2 Update `web/src/pages/SettingsPage.tsx` to display `last_full_sync_at` and add a **Full reconcile** button (`runSync({ full: true })`) alongside **Sync now**.
- [x] 5.3 Update `web/src/pages/EventsPage.tsx` with year selector, title filter input, Event cover thumbnail (`loading="lazy"`), total count, and **Load more** pagination; update `web/src/pages/PeoplePage.tsx` **View photos** panel with `limit: 60` + **Load more** pagination.
- [x] 5.4 Upgrade `web/src/components/Lightbox.tsx` (and styles in `web/src/styles.css`) with optional `items` & `onNavigate` props, `← Prev` / `Next →` header controls + `N / M` indicator, `Escape` / `ArrowLeft` / `ArrowRight` keyboard handlers (disabled while focused inside form inputs), and horizontal touch swipe; wire `items` + `onNavigate` in `TimelinePage.tsx`, `PeoplePage.tsx`, `CollectionsPage.tsx`, and `EventsPage.tsx`.
- [x] 5.5 Update and expand Vitest suites (`PairingGate.test.tsx`, `PeopleAndGrouping.test.tsx`, `SettingsPage.test.tsx`, `TimelinePage.test.tsx`) to cover cookie-based pairing/logout without `?token=`, Events filtering/pagination, People View photos `Load more`, Settings Full reconcile, and Lightbox keyboard/button/swipe navigation.

## 6. Verification
- [x] 6.1 Run `uv run --directory services/hub pytest && uv run --directory services/hub ruff check src tests` (all green).
- [x] 6.2 Run `npm --prefix services/proton-connector test && npm --prefix services/proton-connector run typecheck` (all green).
- [x] 6.3 Run `npm --prefix web test && npm --prefix web run build` (all green).
