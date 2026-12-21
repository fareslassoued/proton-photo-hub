# Proposal: Open-Source Standards & Deployment Packaging

## Why

Proton Photo Hub is functionally ready for public open-source publication (`v0.1.0`), but currently lacks an OSI license, third-party model-weight legal notices, CI automation, security/contribution/conduct governance docs, issue/PR templates, deployment packaging (Docker/`systemd`/Tailscale), and refreshed `README.md` / `.env.example` reflecting Milestones 1 and 2.

## What Changes

- **Legal & notices**: Add Apache-2.0 `LICENSE` and `NOTICE` (including an unofficial-project disclaimer for Proton AG and third-party runtime ML model weight notices for EmbeddingGemma 2, InsightFace `buffalo_l`, RapidOCR, and `@protontech/*` SDKs).
- **Governance & templates**: Add `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CHANGELOG.md`, `.github/ISSUE_TEMPLATE/{bug_report.yml,feature_request.yml,config.yml}`, and `.github/PULL_REQUEST_TEMPLATE.md`.
- **GitHub Actions CI**: Add `.github/workflows/ci.yml` running hub (`uv` Python 3.12 `ruff` + `pytest`), connector (Node 24 `typecheck` + `test`), and web (Node 24 `test` + `build`) on push/PR using frozen lockfiles.
- **Refreshed user docs & env template**: Update `README.md` and `.env.example` to document cookie-backed LAN pairing (no `?token=`), incremental sync + 24h full reconcile, HTTP `Range` streaming, OCR paused by default, multi-prototype faces, video thumbnail search, Timeline tag chips / 1-click Smart Collections, model weight terms, and the unofficial Proton disclaimer.
- **Deployment packaging**: Add multi-stage `Dockerfile` (with `ARG INSTALL_ML=false`), `.dockerignore`, `compose.yaml`, and `docs/deployment.md` covering `systemd --user`, Tailscale LAN/HTTPS, Docker Compose (CPU and NVIDIA GPU), headless session storage, backup/restore, and security hardening.

## Out of Scope

- Any code changes inside `services/hub/`, `services/proton-connector/`, or `web/`.
- Git remote configuration, pre-publish privacy/fixture sweep, and `v0.1.0` tagging (handled in Milestone 4).

## Capabilities

### New Capabilities

_(None — governance, CI, documentation, and deployment packaging only; archive with `--skip-specs`.)_

### Modified Capabilities

_(None.)_

## Impact

- Confined strictly to root files, `.github/`, and `docs/deployment.md` — zero overlap with `intelligence-search-ux`.
