# Contributing to Proton Photo Hub

Thanks for your interest in contributing! Proton Photo Hub is an unofficial
community project (not affiliated with, endorsed by, or sponsored by Proton AG).
By participating, you agree to follow our [Code of Conduct](CODE_OF_CONDUCT.md).

## Prerequisites

- **Python 3.12** and [`uv`](https://docs.astral.sh/uv/)
- **Node.js 24+** and **npm**
- Optional on Linux/WSL2: `libsecret-tools` and a keyring daemon for storing
  Proton sessions in the OS keyring. Headless environments fall back to an
  AES-256-GCM encrypted file store automatically.
- Optional for real ML: a CUDA-capable GPU (CPU works but is slower).

## Repository Map

- `services/hub/` — Python 3.12 FastAPI core, SQLite/sqlite-vec storage, ML
  pipeline, search, grouping, API, and `proton-photo-hub` CLI.
- `services/proton-connector/` — Node 24 / TypeScript read-only Proton Drive
  sidecar.
- `web/` — Vite + React + TypeScript PC web interface.
- `docs/` — architecture decision records and deployment guides.
- `openspec/` — OpenSpec change proposals, specs, design notes, and tasks.
- Root docs: [`README.md`](README.md), [`CONTEXT.md`](CONTEXT.md),
  [`AGENTS.md`](AGENTS.md), [`SECURITY.md`](SECURITY.md),
  [`CHANGELOG.md`](CHANGELOG.md).

## Read Before Changing Behavior

- [`CONTEXT.md`](CONTEXT.md) — authoritative domain vocabulary (Media Item,
  Person, Face Detection, Face Cluster, Collection, Smart Collection, Event,
  Proton Connector, Pairing Token). Use these terms in code, API names, DB
  tables, tests, and UI copy.
- [`AGENTS.md`](AGENTS.md) — repository gotchas (Node 24 Proton SDK hooks, SQLite
  DDL transaction rules, WSL2 CUDA preloading, face clustering overrides,
  Vite/Vitest config separation).
- ADRs:
  - [`docs/adr/0001-proton-native-thumbnails-first-local-hub.md`](docs/adr/0001-proton-native-thumbnails-first-local-hub.md)
  - [`docs/adr/0002-python-core-with-isolated-ts-proton-sidecar.md`](docs/adr/0002-python-core-with-isolated-ts-proton-sidecar.md)
- Active specifications in `openspec/specs/` and in-progress changes in
  `openspec/changes/`. For non-trivial features or behavior changes, propose an
  OpenSpec change (`proposal.md`, `design.md`, `tasks.md`, and capability
  deltas) before or alongside implementation.

## Offline Development Setup

No Proton account, credentials, or GPU are required for development:

```bash
# Python hub environment (Python 3.12)
uv sync --directory services/hub --python 3.12

# Proton Connector sidecar
npm --prefix services/proton-connector ci
npm --prefix services/proton-connector run build

# Web UI
npm --prefix web ci
npm --prefix web run build

# Run against local sample photos with deterministic stub ML (keeps repo-root CWD)
uv run --project services/hub proton-photo-hub serve \
  --source local_folder \
  --local-folder ./sample-photos \
  --ml-backend stub
```

Copy [`.env.example`](.env.example) to `.env` for local configuration. Keep
`.env`, `data/`, generated thumbnails, caches, SQLite databases, and model
weights out of commits (they are gitignored).

## Verification Commands

Run these before opening a pull request (matches CI):

```bash
# Proton Connector: typecheck + build + tests (build first so hub supervisor tests find dist/)
npm --prefix services/proton-connector run typecheck
npm --prefix services/proton-connector run build
npm --prefix services/proton-connector test

# Hub: lint + tests (requires built proton-connector dist/ for launcher tests)
uv run --directory services/hub ruff check src tests
uv run --directory services/hub pytest

# Web: tests + production build
npm --prefix web test
npm --prefix web run build
```

Optional documentation and OpenSpec checks:

```bash
openspec validate <change-name> --strict --no-interactive
```

## Pull Request Guidelines

- Keep changes focused and scoped to the problem you are solving; avoid drive-by
  refactors or unrelated formatting churn.
- Follow existing conventions and the domain vocabulary in `CONTEXT.md`.
- Update `README.md`, `.env.example`, OpenSpec artifacts, and relevant ADRs when
  behavior, configuration, API routes, or deployment steps change.
- Add or update tests for bug fixes and behavior changes. Tests must run offline
  with `HUB_ML_BACKEND=stub` and must not require live Proton credentials or
  downloaded model weights.
- Fill out the pull request template checklist, including the verification
  commands you ran and a privacy review of your diff.
- Never commit secrets, tokens, cookies, Proton session files, `.env` files,
  personal media, or metadata containing real people.

## Strict Privacy Rule

This project handles private photos, biometric data, and Proton sessions. To
protect contributors and users, **do not include any personal data** in code,
tests, fixtures, docs, examples, issues, PRs, commit messages, or logs:

- No real personal names (including names of family members or people in
  photos), real email addresses, or personal handles.
- No real filenames from a personal photo library, EXIF metadata, GPS
  coordinates, or personal media files. Use synthetic names and generated or
  clearly licensed sample images.
- No Proton credentials, session blobs, Pairing Tokens, cookies, API keys, or
  `.env` contents.
- No personal or local network IP addresses, hostnames, or MagicDNS/Tailscale
  identifiers. Use placeholders such as `<hub-hostname>` in documentation.

Use deterministic stubs (`HUB_ML_BACKEND=stub`, local-folder source) and
synthetic fixtures instead.

## Reporting Security Issues

Do not report vulnerabilities through public issues or pull requests. Follow
[`SECURITY.md`](SECURITY.md) and use GitHub Security Advisories for private
reporting.

## License

By contributing, you agree that your contributions will be licensed under the
Apache License, Version 2.0, as described in [`LICENSE`](LICENSE). Third-party
model weights are not redistributed by this repository and remain subject to
their own terms; see [`NOTICE`](NOTICE).
