# Tasks: v02-web-daily-driver-ux

## 1. API Client Types & Helpers
- [ ] 1.1 Update `web/src/api/client.ts` with additive Place fields on `MediaItem` / `ParsedQuery`, `place` filter param on `searchMedia`, optional `detect_video_faces` / `index_batch_size` / `videos_pending_face_scan` fields on `IndexStatusResponse` / `IndexCounts`, `getOriginalDownloadUrl`, and typed helpers: `listSearchPlaces`, `getPlacesStatus`, `backfillPlaces`, `listMediaYears`, `listMemories`, `findSimilarMedia`, `listClusterFaces`, `assignFaces`, and `ignoreFaces`.

## 2. Timeline Daily-Driver Upgrades
- [ ] 2.1 Update `web/src/pages/TimelinePage.tsx` with the "On This Day" Memories strip (default unfiltered Timeline only), clickable Place chips (foldable > 8), `Place:` parsed hint chip, and `place:` serialization inside `buildSmartQuery()`.
- [ ] 2.2 Add the Year quick-jump rail, sticky `YYYY-MM` section headers (chronological mode only — flat relevance grid when `parsed?.semantic_text` is set), and guarded `IntersectionObserver` auto infinite scroll alongside the *Load more* fallback button.

## 3. Lightbox Polish & Discovery
- [ ] 3.1 Update `web/src/components/Lightbox.tsx` with adjacent Next/Prev prefetch (`getMediaDetail` + thumbnail preloading), Download original link (`?download=1`), `Hide faces` / `Show faces` toggle, Place badge (`detail.place_label`), clickable face chips for videos with detected faces, and 1-click **Find similar** strip navigating directly to selected items.

## 4. People Cluster Face Inspector
- [ ] 4.1 Update `web/src/pages/PeoplePage.tsx` with **Inspect faces** button on unnamed Face Cluster cards and in Quick Label, opening a paginated cluster face inspector with checkboxes, Select all / Clear, and batch **Assign selected**, **Create & assign**, **Split to new cluster**, and **Ignore selected** actions with busy states and confirmation toasts.

## 5. Settings Controls & Styling
- [ ] 5.1 Update `web/src/pages/SettingsPage.tsx` to display `videos_pending_face_scan` + **Index pending** button (`runIndex(500)`) and add the **Places (Offline GPS)** card (`getPlacesStatus`, loopback-only **Resolve places** calling `backfillPlaces(2000)`).
- [ ] 5.2 Add clean dark-theme responsive styles in `web/src/styles.css` for sticky month headers, year rail, memories strip, similar strip, download link button, cluster face inspector modal/grid, and selected face tile highlights.

## 6. Verification
- [ ] 6.1 Add `web/src/__tests__/V02DailyDriverUx.test.tsx` covering Timeline Memories, Year quick-jump rail, sticky month headers vs semantic flat mode, Place chips & Smart Collection `place:` serialization, guarded infinite scroll, Lightbox Download / face toggle / Place badge / video face chips / Find similar, People cluster face inspector batch assign/split/ignore, and Settings Places + Index pending controls.
- [ ] 6.2 Run `npm --prefix web test`, `npm --prefix web run build` (keeping `web/vite.config.ts`, `web/vitest.config.ts`, and `web/tsconfig.json` untouched), and `openspec validate v02-web-daily-driver-ux --strict --no-interactive`.
