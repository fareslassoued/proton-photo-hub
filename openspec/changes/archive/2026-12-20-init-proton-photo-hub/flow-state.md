---
change: init-proton-photo-hub
mode: deep
phase: ship
gate: awaiting-ship-approval
lenses: [grill-with-docs]
store: repo
issue: none
pr: none
branch: feat/init-proton-photo-hub
roles:
  implementer: antigravity/orchestrator-neon (default)
  reviewer: antigravity/claude-opus-5-5 (high), opencode/opencode-go/deepseek-v4.1-flash (high)  # user-requested fallback
---

## Key decisions
- Proton-native thumbnails-first hub, read-only (ADR 0001); Python FastAPI Core + SQLite/sqlite-vec + TS Proton sidecar + React Web UI (ADR 0002)
- Runtime: primary PC (`proton-photo-hub`), single launcher command supervising sidecar & serving Web UI
- Indexing: ~5k-50k items; 440M EmbeddingGemma 2 (768d) for photos, thumbs-only for videos; Type2/Type1 thumbs + 2 GB LRU cache
- Sync/search: keyring 2FA login, manual + 15-30m resumable poll, local-folder dev mode; SQL-prefiltered Hybrid Smart Search
- Faces/groups: incremental auto-assign + HDBSCAN unknowns (overrides kept); soft-delete on Proton delete; >12h Events; manual + Smart Collections
- Security/scope: 127.0.0.1 bypass, LAN PIN/QR Pairing Tokens w/ revocation; v1 PC Web UI + `/api/v1/*`, v2 TV, v3 phone

## Handoff
- Done: Phase 3 complete — Standards (Opus 5.5) + Spec (DeepSeek V4.1 Flash) reviews done; all findings fixed & re-verified (hub 50/50 + ruff, TS 9/9 + tsc, web 5/5 + build, OpenSpec valid)
- Next: Gate 2 — ship/PR approval before Phase 4
- Blockers: none
