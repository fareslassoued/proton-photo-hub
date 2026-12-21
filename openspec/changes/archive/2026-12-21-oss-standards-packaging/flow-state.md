---
change: oss-standards-packaging
mode: deep
phase: archive
gate: awaiting-archive-approval
lenses: [grill-with-docs]
store: repo
issue: none
pr: none
branch: t3/oss-standards-packaging
roles:
  implementer: opencode/opencode-go/deepseek-v4.1-flash (high)
  reviewer: antigravity/gemini-pro-orchestrator-neon
---

## Key decisions
- Apache-2.0 `LICENSE` + `NOTICE` (unofficial Proton disclaimer + EmbeddingGemma 2 / InsightFace `buffalo_l` / RapidOCR model-weight notices).
- Full packaging: `Dockerfile` (`INSTALL_ML=false` default), `.dockerignore`, `compose.yaml`, `docs/deployment.md` (`systemd`, Tailscale, Docker CPU/GPU).
- Zero code edits under `services/` or `web/` (strictly disjoint from `intelligence-search-ux`). Archive with `--skip-specs`.

## Handoff
- Done: Phase 2 (`2820eaa`) + Phase 3 remediations (`7eff2a4`) merged to `main` (`4063fc1`); `.env.example` verified 1-to-1 against `HubSettings` (`26/26` keys, `missing=[]`, `extra=[]`).
- Verified: YAML safe_load OK (5/5), relative Markdown links OK, `?token=` absent from `README.md`, `openspec validate --strict` exit 0, zero edits under `services/` or `web/`.
- Next: Gate 3 (Learn & Archive Approval) — confirm optional `AGENTS.md` Learn bullets and `openspec archive oss-standards-packaging --skip-specs`.
- Blockers: none
