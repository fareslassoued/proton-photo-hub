---
change: intelligence-search-ux
mode: deep
phase: archive
gate: awaiting-archive-approval
lenses: [grill-with-docs]
store: repo
issue: none
pr: none
branch: feat/intelligence-search-ux
roles:
  implementer: opencode/opencode-go/deepseek-v4.1-flash (high)
  reviewer: antigravity/gemini-pro-orchestrator-neon
---

## Key decisions
- Core 3 only: multi-prototype face recognition (migration v5, max 5), video thumbnail semantic search (no `index_model_version` bump, no face/OCR on videos), and Timeline tag chips + `from:`/`to:` + inline 1-click Save as Smart Collection.
- Offline GPS Places explicitly deferred to v0.2.
- Strictly confined to `services/hub/` and `web/` (zero overlap with `oss-standards-packaging`).

## Handoff
- Done: Phase 2 (`ab660a8`) + Phase 3 remediations (`0cfb11a`) merged to `main` (`cf6419c`), `web/dist` rebuilt (`index-DwU3KJjG.js`), live GPU server restarted & verified (migration v5 `person_prototypes`, `/index/status`, `/search/tags`, `/people`, Web UI).
- Verified: hub `78 passed` + ruff clean; connector `12 passed` + tsc clean; web `26 passed` + build clean; OpenSpec `--strict` valid; live endpoints `200 OK`.
- Next: Gate 3 (Learn & Archive Approval) — confirm optional `AGENTS.md` Learn bullets and `openspec archive intelligence-search-ux`.
- Blockers: none
