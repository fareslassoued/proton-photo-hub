# Proposal: Harden Sync, Streaming, LAN Auth, and Browsing Scale

## Why

At real library scale (~18,800+ synced Media Items and 1,050+ Events), four foundational gaps block both daily reliability and a clean open-source `v0.1.0` release: routine 15-minute syncs re-walk the entire remote timeline every tick, cached originals lack HTTP `Range` (`206 Partial Content`) support for smooth video seeking, paired LAN browsers pass Pairing Tokens in `?token=` query parameters (leaking secrets into URLs and server logs), and Events / Person-photo / Lightbox views do not paginate or support sequential photo navigation.

## What Changes

- **True incremental sync with periodic full reconciliation**: Add migration `004_incremental_sync_reconcile` (`sync_state.last_full_sync_at`) and configurable `HUB_SYNC_RECONCILE_INTERVAL_HOURS` (default `24`). Routine syncs stop early once a full page contains only already-synced active Media Items; full deletion/backdated reconciliation runs automatically every 24h (or on demand via `POST /api/v1/sync/run?full=true` and a **Full reconcile** control in Settings). Interrupted multi-page runs always resume to completion.
- **HTTP `Range` (`206 Partial Content`) for cached originals**: Serve cached originals via Starlette `FileResponse` (`Accept-Ranges: bytes`, full RFC 7233 `206` seeking and `X-Cache-Status: HIT`) while streaming cache misses as `200 OK` (`Accept-Ranges: none`, `X-Cache-Status: MISS`) into the local LRU cache so replays and seeks hit `206` immediately.
- ****BREAKING** Cookie-backed LAN browser auth & `?token=` removal**: Set an `HttpOnly`, `SameSite=Lax`, `Path=/` cookie (`pph_pairing_token`, `Secure` when served over HTTPS) on `POST /api/v1/pairing/exchange` alongside the JSON `token` (for native/API Bearer clients), add `GET /api/v1/pairing/session` and `POST /api/v1/pairing/logout` (clearing the cookie and revoking the paired device), add CSRF origin/fetch-site guards for cookie-authenticated mutations, and completely remove `?token=` query-parameter authentication and `localStorage` token storage from the web client.
- **Events pagination, Person View photos pagination, and Lightbox navigation**: Extend `GET /api/v1/events` with server-side `limit`, `offset`, `year`, `q`, `total`, `years`, and `cover_thumbnail_url`; paginate **Events** with year/title filtering and cover thumbnails; add **Load more** pagination to **People → View photos**; add **Prev / Next / Esc** keyboard and mobile touch swipe navigation to **Lightbox** across Timeline, People, Collections, and Events.

## Capabilities

### New Capabilities

_(None — all changes refine existing system capabilities.)_

### Modified Capabilities

- `media-sync`: Early-stop incremental sync with 24h / manual full reconciliation, plus HTTP `Range` (`206`) serving for cached originals.
- `lan-device-pairing`: `HttpOnly` cookie session issuance/status/logout for paired LAN browsers, CSRF guards on cookie mutations, and removal of `?token=` query-parameter auth.
- `people-and-grouping`: Server-side paginated and filterable Event listing (`limit`, `offset`, `year`, `q`, `total`, `years`, `cover_thumbnail_url`).
- `pc-web-interface`: Paginated/filterable Events view with covers, paginated Person View photos, Lightbox Prev/Next/Esc + swipe navigation, Settings Full reconcile trigger, and cookie-based LAN pairing without `?token=` URLs.

## Impact

- **Backend (`services/hub/`)**: `config.py`, `db/schema.py` (migration v4), `db/models.py`, `db/repos/sync_cache.py`, `db/repos/grouping.py`, `sync/engine.py`, `sync/cache.py`, `grouping/events.py`, `api/auth.py`, `api/context.py`, `api/routes/media.py`, `api/routes/sync.py`, `api/routes/pairing.py`, `api/routes/events.py`, and corresponding pytest suites.
- **Web UI (`web/`)**: `src/api/client.ts`, `src/App.tsx`, `src/components/Lightbox.tsx`, `src/pages/EventsPage.tsx`, `src/pages/PeoplePage.tsx`, `src/pages/TimelinePage.tsx`, `src/pages/CollectionsPage.tsx`, `src/pages/SettingsPage.tsx`, `src/styles.css`, and Vitest suites.
- **Compatibility**: Existing paired mobile browsers must re-pair once with a 6-digit PIN after `?token=` removal so they receive the `HttpOnly` cookie.
