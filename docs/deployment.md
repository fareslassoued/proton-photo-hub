# Deployment Guide

Proton Photo Hub is designed to run continuously on a personal Linux PC, home
server, or WSL2 machine, and to be reached from phones and TVs over a private
LAN or tailnet. This guide covers:

1. Native Linux/WSL2 deployment with `systemd --user` (including headless session storage and WSL2 CUDA notes)
2. Tailscale WireGuard/LAN access, reverse proxy requirements, and device pairing
3. Docker Compose deployment (CPU, NVIDIA GPU, and container session storage)
4. SQLite and data backup/restore
5. Security hardening

See also: [README.md](../README.md), [SECURITY.md](../SECURITY.md),
[CONTRIBUTING.md](../CONTRIBUTING.md), and [`.env.example`](../.env.example).

> **Security first:** Never expose raw port `8787` to the public internet. Keep
> the hub on host loopback (`127.0.0.1`), bind directly on a trusted private
> LAN/tailnet interface (such as `tailscale0`), or front it with a compliant
> HTTPS reverse proxy (including a configured trusted loopback proxy such as
> `tailscale serve`). Do not enable `tailscale funnel` or router
> port-forwarding for the hub.

## 1. Native Linux / WSL2 with `systemd --user`

### Build the repository

From your checkout (paths below assume `~/proton-photo-hub`; use `%h` in
systemd units so no personal username needs to be hard-coded):

```bash
cd ~/proton-photo-hub

# Hub Python environment (add --extra ml for real local ML, optional)
uv sync --directory services/hub --python 3.12 --extra ml

# Proton Connector sidecar and Web UI
npm --prefix services/proton-connector ci
npm --prefix services/proton-connector run build
npm --prefix web ci
npm --prefix web run build

# Local configuration
cp .env.example .env
chmod 600 .env
```

Edit `.env` for your setup. For real ML with Proton:
`HUB_SOURCE_MODE=proton`, `HUB_ML_BACKEND=real`, `HUB_ML_DEVICE=auto`,
`HUB_HOST=127.0.0.1`. Keep `.env` out of version control.

### Create the user service

Create `~/.config/systemd/user/proton-photo-hub.service`:

```ini
[Unit]
Description=Proton Photo Hub
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
WorkingDirectory=%h/proton-photo-hub
# Adjust PATH so `uv` and Node 24 (`node`) are found by the service.
# Add the directory from `dirname "$(command -v node)"` if Node is not in /usr/bin.
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
# In systemd.exec(5), EnvironmentFile= ALWAYS overrides Environment=.
# Set HUB_HOST, HUB_PORT, HUB_DATA_DIR, etc. in .env (relative paths resolve
# against WorkingDirectory=%h/proton-photo-hub).
Environment=HUB_HOST=127.0.0.1
Environment=HUB_PORT=8787
Environment=HUB_DATA_DIR=%h/proton-photo-hub/data
EnvironmentFile=-%h/proton-photo-hub/.env
ExecStart=%h/.local/bin/uv run --project %h/proton-photo-hub/services/hub proton-photo-hub serve
Restart=on-failure
RestartSec=5
TimeoutStopSec=20

[Install]
WantedBy=default.target
```

Notes:

- `ExecStart` uses `uv run --project` so `WorkingDirectory=%h/proton-photo-hub`
  is preserved — both repo-root `.env` and relative `HUB_DATA_DIR=data` resolve
  directly to `%h/proton-photo-hub/.env` and `%h/proton-photo-hub/data`.
- `ExecStart` must point at an absolute `uv` path; if `uv` lives elsewhere (for
  example `/usr/local/bin/uv`), update the path. The supervisor spawns `node`
  from `PATH`, so make sure Node 24 is on the unit's `PATH`.
- Because `EnvironmentFile=` overrides `Environment=` in `systemd.exec(5)`,
  values present in `.env` always win over the fallback `Environment=` lines
  above. Set `HUB_HOST=127.0.0.1` for loopback-only access, or `0.0.0.0`
  (firewalled to `lo` and `tailscale0` / trusted LAN) for remote pairing.

Enable and start the service:

```bash
systemctl --user daemon-reload
systemctl --user enable --now proton-photo-hub.service
systemctl --user status proton-photo-hub.service
journalctl --user -u proton-photo-hub.service -f
```

### Run at boot without an interactive login (`linger`)

A user service normally starts when the user logs in. To start it at boot:

```bash
loginctl enable-linger "$USER"
loginctl show-user "$USER" -p Linger
```

With linger enabled, the service starts automatically on boot and stays running
across logouts. Verify it is healthy:

```bash
curl -fsS http://127.0.0.1:8787/api/v1/health
# {"status":"ok"}
```

Open `http://127.0.0.1:8787` on the host PC to sign in and manage the hub.

### Session storage: keyring vs encrypted-file fallback

The Proton Connector prefers the OS keyring:

- **Linux/WSL2:** `libsecret-tools` (`secret-tool`) with an unlocked
  `gnome-keyring` session. Install with your distro package manager, for
  example `sudo apt install libsecret-tools gnome-keyring`.
- **macOS:** Keychain via the `security` CLI.

A headless `systemd --user` service often has no unlocked desktop keyring
session, so the connector transparently falls back to an **AES-256-GCM
encrypted file** inside `CONNECTOR_DATA_DIR` (the supervisor sets this to your
`HUB_DATA_DIR`, normally `data/`):

- `data/proton-session.enc` — encrypted Proton session blob
- `data/.session.key` — mode `0600` random 32-byte key file, derived with
  scrypt using the host machine-id and OS user as salt

Optional hardening: set `CONNECTOR_SESSION_KEY` to a long random secret in
`.env` (or a systemd drop-in with `chmod 600`) to override the machine-id/user
salt, which also keeps the derived key stable if the container/machine-id
changes. Treat `data/` as sensitive: restrict it with `chmod 700 data` and use
full-disk encryption. If the keyring is usable for your interactive user but
not the service session, either unlock the keyring for the user session or
accept the encrypted-file fallback.

### WSL2 CUDA notes

- Install a recent NVIDIA Windows driver with WSL2 CUDA support; do not install
  a Linux NVIDIA display driver inside WSL2.
- On WSL2 hosts where a system `libnvidia-ptxjitcompiler.so.1` shadows WSL2's
  driver library, the hub's `detect_safe_torch_device()` preloads
  `/usr/lib/wsl/lib/libcuda.so.1` and WSL2's
  `libnvidia-ptxjitcompiler.so.1` in a probe subprocess before importing
  `torch`, then falls back safely to CPU if the probe fails.
- Leave `HUB_ML_DEVICE=auto` to auto-select CUDA when available. If CUDA still
  fails or you want deterministic behavior, set `HUB_ML_DEVICE=cpu`.
- Model weights are cached on first real ML run under the user's cache
  directory (`~/.cache/huggingface`, plus InsightFace's `~/.insightface`).
  Plan a few GB of free disk space.

## 2. Tailscale WireGuard/LAN Access and Pairing

### Recommended: bind over Tailscale's private WireGuard interface

The hub distinguishes host admin access from remote Pairing Token access using
the direct TCP socket peer (`127.0.0.1` / `::1` = host admin loopback; any
other peer IP = requires a Pairing Token). Binding to `HUB_HOST=0.0.0.0` with a
host firewall allowing port `8787` only on `lo` and `tailscale0` (or setting
`HUB_HOST=<tailscale-ip>`) gives both properties cleanly:

- On the host PC, open `http://127.0.0.1:8787` — socket peer is `127.0.0.1`,
  so loopback admin routes work directly.
- On phones or TVs signed into the same tailnet, open
  `http://<tailscale-ip>:8787` — traffic travels over Tailscale's WireGuard
  encrypted tunnel, and the hub sees a non-loopback `100.x.y.z` peer IP so
  Pairing Token `HttpOnly` cookies and CSRF checks work properly.

Example `ufw` rule restricting port `8787` to loopback and Tailscale only:

```bash
sudo ufw allow in on tailscale0 to any port 8787 proto tcp
sudo ufw deny 8787/tcp
```

### HTTPS with `tailscale serve` (trusted loopback proxy)

To get HTTPS pairing cookies and an installable PWA on your tailnet while the
hub stays bound to host loopback (`HUB_HOST=127.0.0.1`, `HUB_PORT=8787`):

1. Set the public URL in `.env` (use your tailnet MagicDNS name in place of
   `hub.example.ts.net`):
   ```bash
   HUB_PUBLIC_URL=https://hub.example.ts.net
   # Optional: extra comma-separated proxy Host hostnames trusted from loopback.
   # The hostname from HUB_PUBLIC_URL is added automatically.
   # HUB_TRUSTED_PROXY_HOSTS=
   ```
2. Restart the hub so it loads `.env`.
3. Put `tailscale serve` in front of loopback:
   ```bash
   tailscale serve --bg 8787
   tailscale serve status
   curl -fsS https://hub.example.ts.net/api/v1/health
   ```
4. Open `https://hub.example.ts.net` on a paired phone or TV; **Settings →
   Generate pairing PIN** now defaults pairing links/QR payloads to
   `HUB_PUBLIC_URL`. Host administration still uses `http://127.0.0.1:8787`.

`tailscale serve` connects to the hub from loopback with
`Host: hub.example.ts.net` and `X-Forwarded-Proto: https`. Because that Host
matches the configured trusted proxy host set, the hub downgrades the request
from host-admin loopback to remote **Pairing Token** authentication:

- Unauthenticated API/media requests return HTTP 401.
- Loopback-only admin routes (`/api/v1/pairing/pins`,
  `/api/v1/pairing/devices`, `/api/v1/sync/run`, etc.) return HTTP 403 even
  with a valid paired cookie or Bearer token.
- Cookie-authenticated mutations validate `Origin` against the preserved
  `Host` and `X-Forwarded-Proto` (`https://hub.example.ts.net`), and the
  pairing cookie is marked `Secure`.
- Direct requests to `http://127.0.0.1:8787` with loopback `Host` headers keep
  host admin access; loopback literals in `HUB_TRUSTED_PROXY_HOSTS` are
  ignored, and unconfigured non-loopback `Host` headers still return HTTP 403.

`tailscale serve` is tailnet-only by default; do **not** enable
`tailscale funnel` to expose the hub to the public internet. In Docker,
`tailscale serve` on the host only reaches the container over loopback when
the container sees a loopback peer (for example with `network_mode: host`);
otherwise use a non-loopback proxy path below.

### HTTPS Reverse Proxy Requirements

If a reverse proxy connects to the hub from a **loopback** peer (for example
`tailscale serve`, Caddy, or Nginx on the same host), it MUST be explicitly
configured as a trusted proxy:

1. Set `HUB_PUBLIC_URL` to the public HTTPS URL and/or list the exact proxy
   `Host` hostname(s) in `HUB_TRUSTED_PROXY_HOSTS` (comma-separated). The
   hostname from `HUB_PUBLIC_URL` is trusted automatically.
2. Preserve the public `Host` header matching the browser's `Origin`.
3. Send `X-Forwarded-Proto: https` so the hub emits `Secure` pairing cookies.

Then the hub recognizes the trusted loopback proxy, downgrades it to remote
Pairing Token auth, and still keeps loopback-only admin routes blocked from the
proxied browser. Without trusted-proxy configuration, a loopback proxy request
with a non-loopback `Host` is treated as a DNS-rebinding attempt and rejected
with HTTP 403; rewriting `Host` to `127.0.0.1:8787` causes loopback admin trust
or cookie `Origin` mismatch (HTTP 403).

A reverse proxy connecting from a **non-loopback** peer IP (for example a
separate proxy host or container bridge IP, never `127.0.0.1` on host
networking) already lands in the remote auth branch and does not need trusted
proxy hosts, but it MUST still:

1. Preserve the public `Host` header matching the browser's `Origin`.
2. Send `X-Forwarded-Proto: https` so the hub emits `Secure` pairing cookies.

Never rewrite `Host` to `127.0.0.1:8787`; `validate_cookie_csrf()` compares
`Origin` against the preserved `Host`, so every cookie-authenticated
`POST`/`PATCH`/`DELETE` would return HTTP 403.

### Alternative: trusted LAN binding

If you are not using Tailscale and trust every device on your LAN:

- Set `HUB_HOST=0.0.0.0` (or `--host 0.0.0.0`) and restart the hub.
- Restrict access with your host firewall/network; never forward port `8787` on
  your router.
- LAN traffic is plain HTTP unless you add a compliant TLS reverse proxy (see
  above), so the pairing cookie will not be marked `Secure`. Prefer Tailscale
  WireGuard when accessing remotely.

### Pairing walkthrough (phone or TV browser)

1. On the host PC, open the hub and go to **Settings → LAN Device Pairing**.
2. Click **Generate pairing PIN**. A single-use 6-digit PIN is created (valid
   for `HUB_PAIRING_PIN_TTL_SECONDS`, 300 seconds by default) together with a
   QR payload.
3. On the phone or TV, open the hub URL (`https://<hub-hostname>` on Tailscale,
   or your trusted LAN URL) and enter the 6-digit PIN and a device name (for
   example "Living Room TV").
   - The browser calls `POST /api/v1/pairing/exchange` and receives an
     `HttpOnly; SameSite=Lax; Path=/` cookie (`pph_pairing_token`, `Secure`
     over HTTPS). The web UI does not store tokens in `localStorage` or in
     URLs, and Pairing Tokens in URL query parameters are rejected.
   - Native/API clients may call the same endpoint and send the returned token
     as `Authorization: Bearer <token>`.
   - PIN exchange is rate-limited per client IP and globally; expired or
     reused PINs return HTTP 401.
4. The paired browser shows the hub immediately. Session state can be checked
   with `GET /api/v1/pairing/session`. Clicking **Unpair** (or calling
   `POST /api/v1/pairing/logout`) clears the cookie and revokes that device.
5. To revoke any device later, on the host PC open **Settings → Paired Devices
   → Revoke**. Revocation takes effect on the very next request.

Cookie-authenticated state-changing requests (`POST`, `PATCH`, `DELETE`) must
come from the same origin (`Origin` / `Sec-Fetch-Site` checks) to prevent CSRF.
Existing paired browsers from older versions must pair once more with a PIN to
receive the cookie.

## 3. Docker Compose (CPU and NVIDIA GPU)

The repository ships a multi-stage [Dockerfile](../Dockerfile) and
[`compose.yaml`](../compose.yaml). The image builds the Web UI and Proton
Connector from Node 24, copies the `node` binary and `uv` into a
`python:3.12-slim` runtime, installs the Hub with a frozen lockfile, and runs as
the non-root user `app` (uid/gid `10001`).

### Prepare host directories (CPU or GPU)

All bind mounts must be writable by uid/gid `10001` (the `app` user in the
image). Set `chmod 700 data` **before** `chown` so it runs cleanly without
`sudo`:

```bash
mkdir -p data model-cache insightface-cache
chmod 700 data
sudo chown -R 10001:10001 data model-cache insightface-cache
```

`./data` holds `hub.sqlite`, `thumbnails/`, the original LRU cache, pairing
data, and (in containers) the encrypted Proton session fallback.
`./model-cache` maps to `/home/app/.cache` (Hugging Face / tool caches) and
`./insightface-cache` maps to `/home/app/.insightface` so InsightFace
`buffalo_l` weights persist across container recreations.

### CPU deployment (default)

`compose.yaml` defaults to `INSTALL_ML=false` and `HUB_ML_BACKEND=stub` so the
image boots cleanly without the ML extra:

```bash
# Optional: create a local .env for compose variable interpolation.
# NOTE: .env.example sets HUB_SOURCE_MODE=local_folder; in Docker, either:
#   - set HUB_SOURCE_MODE=proton in .env (recommended for Proton Drive), OR
#   - uncomment HUB_LOCAL_FOLDER_PATH and ./sample-photos:/sample-photos:ro in compose.yaml.
cp .env.example .env

# Build with INSTALL_ML=false (default; stub backend without ML extra)
docker compose build

# Start in the background
docker compose up -d

# Check health and logs
docker compose ps
docker compose logs -f proton-photo-hub
curl -fsS http://127.0.0.1:8787/api/v1/health
```

The default port mapping is `127.0.0.1:8787:8787` (host loopback only). For
direct Pairing Token access from a phone or TV on Tailscale or a trusted LAN,
update the `ports:` mapping in `compose.yaml` to bind `<tailscale-ip>:8787:8787`
or `0.0.0.0:8787:8787` (firewalled to `lo` and `tailscale0` / trusted LAN) —
never expose it to the public internet. See Section 2 for direct tailnet/LAN
binding or for HTTPS through a configured trusted loopback proxy (such as
`tailscale serve` with `HUB_PUBLIC_URL` when the container sees loopback peers,
for example with `network_mode: host`).

### NVIDIA GPU deployment

1. Install the NVIDIA Container Toolkit on the Docker host and confirm
   `docker run --rm --gpus all <cuda-image> nvidia-smi` works (use any CUDA
   image available to you).
2. Build with the optional ML dependencies installed:
   ```bash
   INSTALL_ML=true docker compose build --no-cache
   ```
   `INSTALL_ML=true` adds `--extra ml` to `uv sync`, installing PyTorch,
   transformers/sentence-transformers, InsightFace, ONNX Runtime, and RapidOCR
   plus the minimal GL/OpenMP system libraries they need.
3. Uncomment the `deploy.resources.reservations.devices` NVIDIA block in
   `compose.yaml`, set **both** `INSTALL_ML=true` and `HUB_ML_BACKEND=real`
   (plus `HUB_ML_DEVICE=auto` or `cuda`) in `.env` or `compose.yaml`, and start:
   ```bash
   docker compose up -d
   ```
4. Verify CUDA visibility inside the container (for the GPU build):
   ```bash
   docker compose run --rm --entrypoint /app/services/hub/.venv/bin/python \
     proton-photo-hub -c "import torch; print(torch.cuda.is_available())"
   ```
   Keep `HUB_OCR_ENABLED=false` unless you intentionally enable local OCR.

### Headless session storage in containers

Containers have no OS keyring daemon. The Proton Connector therefore uses its
AES-256-GCM encrypted-file fallback inside `CONNECTOR_DATA_DIR`, which the
supervisor points at `HUB_DATA_DIR=/data`:

- `/data/proton-session.enc`
- `/data/.session.key` (mode `0600`)

Both live in the persisted `./data` volume. Because the key file sits beside
the encrypted session, protect the volume with host permissions and full-disk
encryption. For a stable key salt across container recreation (and to avoid
relying on the container's machine-id), set `CONNECTOR_SESSION_KEY` to a long
random secret in the compose environment or a Docker secret.

### Docker troubleshooting: loopback-only admin routes

Admin actions (Proton sign-in, **Sync**, **Full reconcile**, **Generate pairing
PIN**, **Revoke**, OCR/index batch runs) require the hub to see a direct
loopback peer. Some Docker Desktop / bridge-network setups present published
connections as a bridge gateway address instead of `127.0.0.1`, so the hub may
reject those admin actions with HTTP 403 even from the host PC. If this
happens:

- On Linux, you can run the container with host networking (`network_mode:
  host`) and `HUB_HOST: 127.0.0.1` so the hub binds host loopback directly, or
- Use the native `systemd --user` deployment for admin actions and pairing
  management. Paired LAN clients are unaffected once devices are paired.

## 4. Backup and Restore

The single source of local state is `data/hub.sqlite` (SQLite WAL mode). For a
consistent online backup, always use SQLite's backup API or the `sqlite3
.backup` command rather than copying the database file while it is in use.

Also back up `data/thumbnails/` (cached thumbnails and face crops referenced by
the database) for fast recovery without re-downloading. `data/cache/originals/`
is a bounded LRU cache and can be omitted. Treat all backups as private: they
contain metadata, thumbnails, biometric vectors, and possibly encrypted Proton
session files.

### Native installation

```bash
mkdir -p backups

# Consistent online SQLite backup (safe while the hub is running)
sqlite3 data/hub.sqlite ".backup 'backups/hub-$(date +%F).sqlite'"

# Optional: thumbnails and encrypted session files
rsync -a data/thumbnails/ "backups/thumbnails-$(date +%F)/"
```

If the `sqlite3` CLI is not installed, use Python's built-in `sqlite3` module:

```bash
python3 - <<'PY'
import sqlite3
from datetime import date
src = sqlite3.connect("data/hub.sqlite")
dst = sqlite3.connect(f"backups/hub-{date.today().isoformat()}.sqlite")
src.backup(dst)
dst.close()
src.close()
PY
```

### Docker Compose

Because host `./data` is owned by uid/gid `10001` with mode `0700`, remove the
temporary backup file inside the container and use `sudo` for host-side
`rsync`/`cp` steps:

```bash
mkdir -p backups

# Online backup inside the container, copy it to the host, and clean up inside /data
docker compose exec -T proton-photo-hub python3 -c \
  "import sqlite3; s=sqlite3.connect('/data/hub.sqlite'); d=sqlite3.connect('/data/hub-backup.sqlite'); s.backup(d); d.close(); s.close()"
docker compose cp proton-photo-hub:/data/hub-backup.sqlite \
  "backups/hub-$(date +%F).sqlite"
docker compose exec -T proton-photo-hub rm -f /data/hub-backup.sqlite

sudo rsync -a data/thumbnails/ "backups/thumbnails-$(date +%F)/"
```

### Restore (native)

Stop the hub before replacing the database so no writer is active:

```bash
systemctl --user stop proton-photo-hub

# Keep the current state as a safety copy
cp data/hub.sqlite "data/hub.sqlite.pre-restore-$(date +%Y%m%d%H%M%S)"
# Remove stale WAL/SHM sidecars from the old database
rm -f data/hub.sqlite-wal data/hub.sqlite-shm

# Restore the backup
cp backups/hub-YYYY-MM-DD.sqlite data/hub.sqlite

# Restored thumbnails (if you backed them up)
rsync -a backups/thumbnails-YYYY-MM-DD/ data/thumbnails/

systemctl --user start proton-photo-hub
curl -fsS http://127.0.0.1:8787/api/v1/health
```

### Restore (Docker Compose)

Restore ownership to uid/gid `10001` before restarting the container so the
non-root `app` user can write to `hub.sqlite` and `thumbnails/`:

```bash
docker compose stop proton-photo-hub

sudo cp data/hub.sqlite "data/hub.sqlite.pre-restore-$(date +%Y%m%d%H%M%S)"
sudo rm -f data/hub.sqlite-wal data/hub.sqlite-shm
sudo cp backups/hub-YYYY-MM-DD.sqlite data/hub.sqlite

sudo rsync -a backups/thumbnails-YYYY-MM-DD/ data/thumbnails/
sudo chown -R 10001:10001 data

docker compose start proton-photo-hub
curl -fsS http://127.0.0.1:8787/api/v1/health
```

After restoring, verify Timeline, People, and Settings in the web UI. If you
restored an older database, run a **Full reconcile** from Settings to catch up
deletions and backdated items with Proton.

## 5. Security Hardening Checklist

- **Never expose port 8787 directly to the public internet.** Do not enable
  `tailscale funnel` or router port-forwarding. Bind to loopback, a trusted
  private LAN, or a `tailscale0` WireGuard interface only.
- **Keep loopback default when local-only.** Leave `HUB_HOST=127.0.0.1` unless
  you need paired devices on a trusted LAN or tailnet (see Section 2 for
  firewall and HTTPS reverse proxy requirements).
- **Protect secrets and data.** Restrict `.env` (`chmod 600`), `data/` (`chmod
  700`), and model cache directories (`model-cache/`, `insightface-cache/`) to
  the hub user/uid `10001` in containers. Never commit `.env`, session files, or
  pairing data. Use full-disk encryption.
- **Use HTTPS for browser pairing cookies when proxying.** Behind a compliant
  TLS reverse proxy (including a configured trusted loopback proxy such as
  `tailscale serve` with `HUB_PUBLIC_URL`) setting `X-Forwarded-Proto: https`,
  the `HttpOnly` pairing cookie is also marked `Secure`. Over Tailscale
  WireGuard directly, traffic is encrypted at the tunnel layer even when
  accessed over `http://<tailscale-ip>:8787`.
- **Manage paired devices.** Revoke unused devices from **Settings → Paired
  Devices → Revoke**; **Unpair** clears cookies and revokes the calling device.
  PINs are single-use, short-lived, rate-limited, and stored only as hashes.
  Tokens are stored only as SHA-256 hashes and URL query-parameter tokens are
  rejected.
- **Use a stable session secret for containers.** Set a unique, long random
  `CONNECTOR_SESSION_KEY` in the container environment or a Docker secret.
- **Keep Proton access read-only.** Do not run the connector with a different
  account or expose its loopback port; the per-launch `X-Connector-Secret`
  protects the sidecar.
- **Mind model terms.** Real ML downloads third-party weights subject to their
  own licenses/terms; see [`NOTICE`](../NOTICE) and [`SECURITY.md`](../SECURITY.md).
- **Keep images current.** Rebuild Docker images and update the Python/Node
  dependencies when new `0.1.x` releases are published; see
  [`CHANGELOG.md`](../CHANGELOG.md).

For vulnerability reporting and the full threat model, see
[`SECURITY.md`](../SECURITY.md).
