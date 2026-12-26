# Proposal: v02-web-daily-driver-ux

## Why

Daily browsing on an ~18.7k-item Proton Photo Hub library exposes clear usability friction in the React web UI:
1. Scrolling through 18k+ items with a flat grid and repeated *Load more* clicks makes reaching older years slow.
2. Users cannot see "On This Day" throwback memories, filter by resolved offline Places, or jump straight to visually similar photos.
3. The Lightbox lacks Next/Prev prefetching, a Download original button, a face-box visibility toggle, Place badges, and video face overlays.
4. Mixed unnamed face clusters (e.g., look-alike siblings) cannot be inspected face-by-face to cherry-pick, split, assign, or ignore specific detections before naming.
5. Settings lacks controls and status counters for offline Places backfill and video thumbnail face detection.

## What Changes

Strictly scoped to `web/**` (Track B of parallel Wave 1; implemented against the locked shared API contract alongside Track A `v02-hub-places-video-perf`):

- **API client (`web/src/api/client.ts`)**: Add typed helpers and additive response fields for Places, Years, Memories, Similar items, original download URL (`?download=1`), cluster face inspection, batch face assign/ignore, and extended index status.
- **Timeline (`web/src/pages/TimelinePage.tsx`)**: Sticky month/year section headers in chronological views, a **Year quick-jump rail**, `IntersectionObserver` automatic infinite scroll (with *Load more* fallback), an **"On This Day" Memories strip** on the default Timeline, clickable **Place chips**, Place parsed chips, and `place:` serialization in **Save as Smart Collection**.
- **Lightbox (`web/src/components/Lightbox.tsx`)**: Background prefetch for Next/Prev item details + thumbnails, **Download original** button (`?download=1`), **Hide/Show faces** toggle (rendering face overlays/tags on both photos and videos when present), **Place badge**, and a collapsible/inline **Find similar** strip powered by `GET /api/v1/media/{uid}/similar`.
- **People (`web/src/pages/PeoplePage.tsx`)**: **Inspect faces** drawer/modal for any unnamed Face Cluster showing all face crops with checkboxes for cherry-picking **Assign to person / Create new person**, **Split to new cluster**, and **Ignore selected** (plus select all / clear).
- **Settings (`web/src/pages/SettingsPage.tsx`)**: Offline **Places resolution** card (resolved/pending/distinct counts + loopback-only **Resolve places** button) and **Video face indexing** status / **Index pending** trigger inside the Sync & Local Indexing card.

## Capabilities

### Modified Capabilities
- `pc-web-interface`: Upgrades Timeline browsing at scale (sticky headers, Year rail, infinite scroll, Memories, Place chips), Lightbox daily-driver controls (prefetch, Download, face toggle, Place badge, video faces, Find similar), People cluster face inspector with batch cherry-pick actions, and Settings Places + video-face indexing controls.

## Non-Goals (Out of Scope for Track B)

- Changes under `services/**` (Track A owns `services/hub/**`; connector untouched).
- Changes to `web/vite.config.ts`, `web/vitest.config.ts`, or `web/tsconfig.json` (must stay separate/unchanged per `AGENTS.md`).
- Root doc updates (`README.md`, `NOTICE`, `.env.example`, `CHANGELOG.md`) — deferred to Wave 2.
- PWA service worker / Google TV client (Direction 1 deferred).
