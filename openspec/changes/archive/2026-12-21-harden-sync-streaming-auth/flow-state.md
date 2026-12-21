---
change: harden-sync-streaming-auth
mode: deep
phase: archive
gate: awaiting-archive-approval
lenses: [grill-with-docs]
store: repo
issue: none
pr: none
branch: feat/harden-sync-streaming-auth
roles:
  implementer: opencode/opencode-go/deepseek-v4.1-flash (high)
  reviewer: antigravity/gemini-pro-orchestrator-neon
---

## Key decisions
- Incremental sync stops early on all-known pages; 24h auto full-reconcile (`last_full_sync_at`, migration v4 skipping errored rows) + manual `?full=true` (resets cursor to walk from page 0).
- Cache HIT serves `FileResponse` with `stat_result` (`206 Range`, `X-Cache-Status: HIT`); MISS streams `200 OK` (`Accept-Ranges: none`).
- Removed `?token=`; paired browsers use `HttpOnly; SameSite=Lax` cookie (`pph_pairing_token`) with strict scheme/host/port CSRF checks + `/pairing/session` + `/pairing/logout`.
- Paginated Events API (covers on all event endpoints, escaped `LIKE`), People View photos `Load more` (retained on tag), Lightbox nav (modifier-safe keys + swipe).

## Handoff
- Done: Phase 2 (OpenCode) + Phase 3 reviews remediated (`b85d8d0`), Gate 2 approved, merged to `main` (`cd5a9fb`), live GPU server restarted & verified (migration v4 applied, `/pairing/session`, `/sync/status`, paginated `/events` with covers, Web UI).
- Verified: hub `69 passed` + ruff clean; connector `12 passed` + tsc clean; web `18 passed` + build clean; OpenSpec `--strict` valid; live endpoints `200 OK`.
- Next: Gate 3 (Learn & Archive Approval) — confirm optional `CONTEXT.md` Learn note and `openspec archive harden-sync-streaming-auth`.
- Blockers: none
