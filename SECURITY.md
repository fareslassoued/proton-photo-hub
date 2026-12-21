# Security Policy

## Supported Versions

Proton Photo Hub is pre-1.0 software. Security fixes are provided for the latest
`0.1.x` release only.

| Version | Supported |
| ------- | --------- |
| 0.1.x   | Yes       |
| < 0.1   | No        |

## Reporting a Vulnerability

Please report security vulnerabilities **privately** through GitHub Security
Advisories:

1. On the repository page, open the **Security** tab.
2. Select **Report a vulnerability** to open a private advisory draft.
3. Include a concise description, affected version/commit, reproduction steps
   or proof of concept, and the impact you observed.

Do not open a public GitHub issue, discussion, or pull request for an
unreported vulnerability. Do not attach real secrets, Proton session files,
Pairing Tokens, cookies, `.env` files, personal media, real names, or personal
contact details to the advisory. Redact logs and use synthetic test data.

You can expect an initial acknowledgement once a maintainer reviews the
advisory and follow-up questions if reproduction details are needed. Please
allow time for a fix and coordinated disclosure before publishing details.

## Local Threat Model

Proton Photo Hub is designed to run on a personal PC or home server on a
trusted local network or private tailnet. Its security model assumes the host
machine and OS user account are trusted.

### Host loopback trust and admin routes

- Requests from the direct socket peer `127.0.0.1` or `::1` are trusted without
  a Pairing Token. Forwarding headers such as `X-Forwarded-For` and `Forwarded`
  are ignored when determining loopback origin.
- Loopback requests are checked against the `Host`, `Origin`, and
  `Sec-Fetch-Site` headers to guard against DNS-rebinding and cross-site
  browser attacks.
- Administrative routes (`POST /api/v1/auth/login`, `POST /api/v1/sync/run`,
  `POST /api/v1/ocr/run`, `POST /api/v1/index/run`, `POST /api/v1/pairing/pins`,
  `GET /api/v1/pairing/devices`, and paired-device revocation) require the
  direct loopback peer and are rejected with HTTP 403 otherwise.

### LAN pairing and session authentication

- Non-loopback clients must present a revocable Pairing Token issued by
  exchanging a short-lived, single-use 6-digit PIN (`HUB_PAIRING_PIN_TTL_SECONDS`,
  300 seconds by default). The PIN exchange endpoint is rate-limited per client
  IP and globally.
- Browser clients receive an `HttpOnly; SameSite=Lax; Path=/` cookie
  (`pph_pairing_token`, with `Secure` set when served over HTTPS or via
  `X-Forwarded-Proto: https`). Non-browser API clients send
  `Authorization: Bearer <token>`. URL query-parameter authentication
  (`?token=`) is not accepted.
- Cookie-authenticated state-changing requests (`POST`, `PATCH`, `DELETE`) are
  checked against `Origin` and `Sec-Fetch-Site` to block cross-site request
  forgery.
- Pairing Tokens are stored only as SHA-256 hashes in SQLite, are per-device,
  and can be revoked immediately from Settings or the loopback-only pairing
  API. Logging out revokes the calling device.

### Read-only Proton access

- Proton Drive is accessed strictly read-only. The Proton Connector never
  uploads, edits, deletes, or re-tags content in Proton Drive.
- The connector sidecar listens only on loopback and requires a per-launch
  `X-Connector-Secret` header for all endpoints other than its small health
  check.

### Session storage

- On hosts with an unlocked OS keyring, the connector stores the Proton session
  in the OS keyring (`secret-tool` on Linux, Keychain `security` on macOS).
- Where no keyring is available (for example headless Linux or WSL2), the
  connector falls back to an AES-256-GCM encrypted file under
  `CONNECTOR_DATA_DIR` (`proton-session.enc` plus a mode-`0600` key file
  `.session.key`). Anyone who can read the entire data directory and knows the
  host's machine/user salt can decrypt it, so protect `data/` with restrictive
  permissions and full-disk encryption, and optionally provide an explicit
  `CONNECTOR_SESSION_KEY` secret.
- Never copy session files, key files, or `.env` files into issues, pull
  requests, backups shared outside your control, or logs.

### Privacy and telemetry

- The hub has zero telemetry and does not phone home. Thumbnails, embeddings,
  Face Detections, OCR text, search queries, and metadata stay on the local
  machine.
- In optional real ML mode, the Python ML libraries download third-party model
  weights from their upstream model hosts on first use. No user media is sent
  as part of those downloads.

### Out of scope

- Attacks requiring root/administrator access, physical access, a compromised
  host OS, or a malicious browser extension in the user's browser.
- Exposing port `8787` directly to the public internet. Use loopback only,
  bind over a trusted private network or Tailscale interface (WireGuard), or
  place a properly configured non-loopback HTTPS reverse proxy in front of the
  hub with `tailscale funnel` and router port-forwarding disabled. See
  [docs/deployment.md](docs/deployment.md).
- Vulnerabilities in Proton AG services, the Proton SDKs themselves, or
  third-party model weights. Report those to their respective upstream
  maintainers.

## Security Hardening Checklist

- Keep `HUB_HOST=127.0.0.1` unless you intentionally need trusted-LAN access.
- Never expose raw port `8787` to the public internet; use Tailscale or a VPN.
- Restrict `data/` to the hub user (`chmod 700 data`), keep `.env` private
  (`chmod 600 .env`), and enable full-disk encryption.
- Use HTTPS (via a non-loopback TLS reverse proxy that preserves `Host` and
  sets `X-Forwarded-Proto: https`; see [docs/deployment.md](docs/deployment.md))
  so pairing cookies carry `Secure`. Over Tailscale WireGuard directly, traffic
  is encrypted by WireGuard even when served as plain HTTP on the tailnet IP.
- Revoke unused paired devices promptly and sign out to clear sessions.
- Run the latest `0.1.x` release and review [CHANGELOG.md](CHANGELOG.md).

See [CONTRIBUTING.md](CONTRIBUTING.md) for development practices and
[docs/deployment.md](docs/deployment.md) for hardened deployment options.
