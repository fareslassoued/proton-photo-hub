# Tasks: Open-Source Standards & Deployment Packaging

## 1. Legal & Notices
- [x] 1.1 Add verbatim Apache-2.0 `LICENSE` (`Copyright 2026 Proton Photo Hub Contributors`).
- [x] 1.2 Add `NOTICE` with unofficial Proton AG disclaimer, EmbeddingGemma 2 / InsightFace `buffalo_l` / RapidOCR model-weight notices, and `@protontech/*` SDK acknowledgment.

## 2. Governance & Templates
- [x] 2.1 Add `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, and `CHANGELOG.md`.
- [x] 2.2 Add `.github/ISSUE_TEMPLATE/bug_report.yml`, `.github/ISSUE_TEMPLATE/feature_request.yml`, `.github/ISSUE_TEMPLATE/config.yml`, and `.github/PULL_REQUEST_TEMPLATE.md`.

## 3. GitHub Actions CI
- [x] 3.1 Add `.github/workflows/ci.yml` running `hub` (`ruff` + `pytest` via `uv` Python 3.12 frozen lockfile), `proton-connector` (Node 24 `npm ci` + `typecheck` + `test`), and `web` (Node 24 `npm ci` + `test` + `build`) on push to `main` and pull requests.

## 4. Refreshed Documentation & Environment Template
- [x] 4.1 Refresh `.env.example` to cover every `HubSettings` field (including Milestone 1 and Milestone 2 keys).
- [x] 4.2 Refresh `README.md` with unofficial disclaimer, Milestones 1–2 features, cookie-backed LAN pairing (removing `?token=`), third-party model weight terms, and links to governance docs and `docs/deployment.md`.

## 5. Deployment Packaging & Verification
- [x] 5.1 Add multi-stage `Dockerfile` (`ARG INSTALL_ML=false`, non-root user `app`, healthcheck), `.dockerignore`, and `compose.yaml` (default loopback binding with commented LAN/Tailscale & NVIDIA GPU examples).
- [x] 5.2 Add `docs/deployment.md` covering `systemd --user`, Tailscale HTTPS/LAN, Docker Compose CPU/GPU, headless session storage, SQLite backup/restore, and security hardening.
- [x] 5.3 Verify YAML syntax for `.github/workflows/ci.yml`, `.github/ISSUE_TEMPLATE/*.yml`, and `compose.yaml`; verify relative Markdown links; verify `.env.example` covers all `HubSettings` keys; verify zero edits under `services/` or `web/`.
