## Summary

<!-- What does this change and why? Link related issues or OpenSpec changes. -->

## Scope

- [ ] Diff is focused on this change; no unrelated refactors or formatting churn
- [ ] No generated or local runtime artifacts are included (`data/`, `dist/`, `node_modules/`, `.env`, `*.sqlite*`)
- [ ] OpenSpec change/spec and `CONTEXT.md` / ADR docs are updated when behavior or terminology changed

## Verification

- [ ] `uv run --directory services/hub ruff check src tests`
- [ ] `uv run --directory services/hub pytest`
- [ ] `npm --prefix services/proton-connector run typecheck`
- [ ] `npm --prefix services/proton-connector test`
- [ ] `npm --prefix web test`
- [ ] `npm --prefix web run build`

<!-- Note any command you could not run and why. -->

## Privacy Sweep

- [ ] No real personal names, personal email addresses, or handles
- [ ] No real personal filenames, EXIF/GPS metadata, or personal media
- [ ] No Proton credentials, session files, Pairing Tokens, cookies, `.env` contents, or secrets
- [ ] No local network IP addresses, personal hostnames, or Tailscale identifiers
- [ ] Tests use synthetic fixtures and offline `stub` ML / `local_folder` mode
