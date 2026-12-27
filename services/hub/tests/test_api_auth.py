from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from proton_photo_hub.api.app import create_app
from proton_photo_hub.api.auth import PAIRING_COOKIE_NAME, hash_secret
from proton_photo_hub.api.context import HubContext
from proton_photo_hub.config import HubSettings
from proton_photo_hub.db.repositories import PairingRepository


def _make_context(tmp_path: Path, **overrides: object) -> HubContext:
    photos = tmp_path / "photos"
    photos.mkdir(exist_ok=True)
    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
        pairing_pin_ttl_seconds=300,
        **overrides,
    )
    return HubContext.from_settings(settings)


@pytest.mark.asyncio
async def test_loopback_bypass_header_spoofing_and_pairing_lifecycle(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    app = create_app(ctx, start_scheduler=False)
    try:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50000)),
                base_url="http://127.0.0.1:8787",
            ) as local_v4,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("::1", 50001)),
                base_url="http://[::1]:8787",
            ) as local_v6,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.50", 50002)),
                base_url="http://192.168.1.10:8787",
            ) as lan,
        ):
            # Health is open from both loopback and LAN
            assert (await local_v4.get("/api/v1/health")).status_code == 200
            assert (await lan.get("/api/v1/health")).status_code == 200

            # Loopback IPv4 & IPv6 bypass login
            assert (await local_v4.get("/api/v1/media")).status_code == 200
            assert (await local_v6.get("/api/v1/media")).status_code == 200

            # Unauthenticated LAN blocked even with spoofed forwarding headers
            for path in ("/api/v1/media", "/api/v1/search?q=beach", "/api/v1/people"):
                res = await lan.get(path)
                assert res.status_code == 401
            spoofed = await lan.get(
                "/api/v1/media",
                headers={
                    "X-Forwarded-For": "127.0.0.1",
                    "Forwarded": "for=127.0.0.1",
                },
            )
            assert spoofed.status_code == 401

            # Loopback issues 6-digit single-use PIN + QR payload
            pin_res = await local_v4.post("/api/v1/pairing/pins")
            assert pin_res.status_code == 200
            pin_body = pin_res.json()
            pin = pin_body["pin"]
            assert len(pin) == 6 and pin.isdigit()
            assert "qr_payload" in pin_body
            assert pin_body["qr_payload"]["pin"] == pin
            assert pin_body["pair_url"] == f"http://127.0.0.1:8787/#pair={pin}"

            # LAN exchanges PIN for Bearer Pairing Token
            exch = await lan.post(
                "/api/v1/pairing/exchange",
                json={"pin": pin, "device_name": "Living Room TV"},
            )
            assert exch.status_code == 200
            token_data = exch.json()
            token = token_data["token"]
            device_id = token_data["device"]["id"]

            # Reusing PIN fails with 401
            reused = await lan.post(
                "/api/v1/pairing/exchange",
                json={"pin": pin, "device_name": "Replay Attack"},
            )
            assert reused.status_code == 401

            # Expired PIN fails with 401
            pair_repo = PairingRepository(ctx.db)
            past = (datetime.now(UTC) - timedelta(seconds=10)).isoformat()
            pair_repo.create_pin(hash_secret("999999"), expires_at=past)
            expired = await lan.post(
                "/api/v1/pairing/exchange",
                json={"pin": "999999", "device_name": "Late Device"},
            )
            assert expired.status_code == 401

            # Valid Bearer token works on media endpoints, forbidden on loopback-only management
            auth = {"Authorization": f"Bearer {token}"}
            assert (await lan.get("/api/v1/media", headers=auth)).status_code == 200
            assert (await lan.post("/api/v1/pairing/pins", headers=auth)).status_code == 403
            assert (
                await lan.post(f"/api/v1/pairing/devices/{device_id}/revoke", headers=auth)
            ).status_code == 403

            # Loopback lists device with last_used_at populated
            devices_body = (await local_v4.get("/api/v1/pairing/devices")).json()
            assert devices_body["public_url"] is None
            devices = devices_body["devices"]
            assert len(devices) == 1
            assert devices[0]["name"] == "Living Room TV"
            assert devices[0]["last_used_at"] is not None
            assert devices[0]["revoked_at"] is None

            # Revocation takes effect immediately
            rev = await local_v4.post(f"/api/v1/pairing/devices/{device_id}/revoke")
            assert rev.status_code == 200
            assert (await lan.get("/api/v1/media", headers=auth)).status_code == 401
    finally:
        ctx.close()


def _cookie_parts(set_cookie_header: str) -> set[str]:
    return {part.strip().lower() for part in set_cookie_header.split(";")}


@pytest.mark.asyncio
async def test_cookie_auth_csrf_query_token_rejection_session_and_logout(
    tmp_path: Path,
) -> None:
    ctx = _make_context(tmp_path)
    thumb = tmp_path / "thumb.webp"
    thumb.write_bytes(b"thumbnail-bytes")
    ctx.media_repo.upsert(
        uid="m1",
        media_type="photo",
        filename="m1.jpg",
        captured_at="2024-06-01T00:00:00+00:00",
        thumbnail_path=str(thumb),
        thumbnail_variant="type2",
    )
    app = create_app(ctx, start_scheduler=False)
    try:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50020)),
                base_url="http://127.0.0.1:8787",
            ) as local,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.60", 50021)),
                base_url="http://192.168.1.10:8787",
            ) as lan,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.61", 50022)),
                base_url="http://192.168.1.10:8787",
            ) as lan_unauth,
        ):
            pin = (await local.post("/api/v1/pairing/pins")).json()["pin"]
            exch = await lan.post(
                "/api/v1/pairing/exchange",
                json={"pin": pin, "device_name": "Living Room TV"},
            )
            assert exch.status_code == 200
            token = exch.json()["token"]
            device_id = exch.json()["device"]["id"]
            set_cookie = exch.headers["set-cookie"]
            parts = _cookie_parts(set_cookie)
            assert f"{PAIRING_COOKIE_NAME}={token}" in set_cookie
            assert "httponly" in parts
            assert "samesite=lax" in parts
            assert "path=/" in parts
            assert "secure" not in parts
            assert lan.cookies.get(PAIRING_COOKIE_NAME) == token

            # Paired LAN browser authenticates via HttpOnly cookie without headers or query tokens.
            assert (await lan.get("/api/v1/media")).status_code == 200
            assert (await lan.get("/api/v1/media/m1/thumbnail")).status_code == 200
            session = await lan.get("/api/v1/pairing/session")
            assert session.status_code == 200
            assert session.json()["authenticated"] is True
            assert session.json()["mode"] == "paired"
            assert session.json()["device"]["id"] == device_id
            assert session.json()["device"]["name"] == "Living Room TV"

            loopback_session = await local.get("/api/v1/pairing/session")
            assert loopback_session.json() == {
                "authenticated": True,
                "mode": "loopback",
                "device": None,
            }
            unauth_session = await lan_unauth.get("/api/v1/pairing/session")
            assert unauth_session.status_code == 200
            assert unauth_session.json() == {
                "authenticated": False,
                "mode": "unauthenticated",
                "device": None,
            }

            # ?token= query-parameter auth is rejected on all endpoints.
            for path in (
                "/api/v1/media",
                "/api/v1/media/m1/thumbnail",
                "/api/v1/sync/status",
            ):
                rejected = await lan_unauth.get(f"{path}?token={token}")
                assert rejected.status_code == 401
            assert (
                await lan_unauth.get(f"/api/v1/media?token={token}", headers={"Authorization": f"Bearer {token}"})
            ).status_code == 200

            # Cross-site cookie-authenticated mutations are rejected with 403.
            cross_site = await lan.post(
                "/api/v1/events/refresh", headers={"Sec-Fetch-Site": "cross-site"}
            )
            assert cross_site.status_code == 403
            mismatched_origin = await lan.post(
                "/api/v1/events/refresh", headers={"Origin": "https://evil.example"}
            )
            assert mismatched_origin.status_code == 403
            mismatched_port = await lan.post(
                "/api/v1/events/refresh", headers={"Origin": "http://192.168.1.10:9999"}
            )
            assert mismatched_port.status_code == 403
            patch_cross = await lan.patch(
                "/api/v1/events/1",
                json={"title": "Nope"},
                headers={"Sec-Fetch-Site": "cross-site"},
            )
            assert patch_cross.status_code == 403
            delete_cross = await lan.delete(
                "/api/v1/collections/1", headers={"Origin": "https://evil.example"}
            )
            assert delete_cross.status_code == 403
            same_origin = await lan.post(
                "/api/v1/events/refresh",
                headers={"Origin": "http://192.168.1.10:8787"},
            )
            assert same_origin.status_code == 200
            safe_cross_site = await lan.get(
                "/api/v1/media", headers={"Sec-Fetch-Site": "cross-site"}
            )
            assert safe_cross_site.status_code == 200
            bearer_not_csrf_guarded = await lan_unauth.post(
                "/api/v1/events/refresh",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Origin": "https://evil.example",
                },
            )
            assert bearer_not_csrf_guarded.status_code == 200

            # Logout clears cookie and revokes the paired device immediately.
            logout = await lan.post("/api/v1/pairing/logout")
            assert logout.status_code == 200
            assert logout.json() == {
                "logged_out": True,
                "revoked_device_id": device_id,
            }
            clear_header = logout.headers.get("set-cookie", "")
            assert PAIRING_COOKIE_NAME in clear_header
            assert "max-age=0" in clear_header.lower() or "expires=" in clear_header.lower()
            assert PAIRING_COOKIE_NAME not in lan.cookies
            session_after = await lan.get("/api/v1/pairing/session")
            assert session_after.json()["authenticated"] is False
            assert (await lan.get("/api/v1/media")).status_code == 401
            assert (
                await lan_unauth.get(
                    "/api/v1/media", headers={"Authorization": f"Bearer {token}"}
                )
            ).status_code == 401
            devices = (await local.get("/api/v1/pairing/devices")).json()["devices"]
            device = next(d for d in devices if d["id"] == device_id)
            assert device["revoked_at"] is not None
            assert device["active"] is False

            unauth_logout = await lan_unauth.post("/api/v1/pairing/logout")
            assert unauth_logout.status_code == 200
            assert unauth_logout.json() == {"logged_out": True, "revoked_device_id": None}
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_pairing_exchange_sets_secure_cookie_on_https_and_forwarded_proto(
    tmp_path: Path,
) -> None:
    ctx = _make_context(tmp_path)
    app = create_app(ctx, start_scheduler=False)
    try:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50030)),
                base_url="http://127.0.0.1:8787",
            ) as local,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.70", 50031)),
                base_url="https://192.168.1.10:8787",
            ) as https_lan,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.71", 50032)),
                base_url="http://192.168.1.10:8787",
            ) as proxied_lan,
        ):
            pin = (await local.post("/api/v1/pairing/pins")).json()["pin"]
            https_exchange = await https_lan.post(
                "/api/v1/pairing/exchange",
                json={"pin": pin, "device_name": "HTTPS Browser"},
            )
            assert https_exchange.status_code == 200
            assert "secure" in _cookie_parts(https_exchange.headers["set-cookie"])

            pin2 = (await local.post("/api/v1/pairing/pins")).json()["pin"]
            proxied_exchange = await proxied_lan.post(
                "/api/v1/pairing/exchange",
                json={"pin": pin2, "device_name": "Proxied Browser"},
                headers={"X-Forwarded-Proto": "https"},
            )
            assert proxied_exchange.status_code == 200
            assert "secure" in _cookie_parts(proxied_exchange.headers["set-cookie"])

            # Cross-scheme Origin, malformed Origin port, and same-site without Origin all return 403.
            proxied_token = proxied_exchange.json()["token"]
            https_token = https_exchange.json()["token"]
            proxied_lan.cookies.set(PAIRING_COOKIE_NAME, proxied_token)
            cross_scheme = await proxied_lan.post(
                "/api/v1/collections",
                json={"name": "BadScheme", "kind": "manual"},
                headers={
                    "X-Forwarded-Proto": "https",
                    "Origin": "http://192.168.1.10:8787",
                },
            )
            assert cross_scheme.status_code == 403

            https_lan.cookies.set(PAIRING_COOKIE_NAME, https_token)
            bad_port = await https_lan.post(
                "/api/v1/collections",
                json={"name": "BadPort", "kind": "manual"},
                headers={"Origin": "https://192.168.1.10:99999"},
            )
            assert bad_port.status_code == 403

            same_site_no_origin = await https_lan.post(
                "/api/v1/collections",
                json={"name": "SameSiteNoOrigin", "kind": "manual"},
                headers={"Sec-Fetch-Site": "same-site"},
            )
            assert same_site_no_origin.status_code == 403
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_loopback_dns_rebinding_guard_rate_limit_and_pin_collision(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    app = create_app(ctx, start_scheduler=False)
    try:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50010)),
                base_url="http://127.0.0.1:8787",
            ) as local,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.77", 50011)),
                base_url="http://192.168.1.10:8787",
            ) as lan,
        ):
            # Spoofed Host, cross-origin Origin, and Sec-Fetch-Site: cross-site rejected
            evil_host = await local.get("/api/v1/media", headers={"Host": "evil.example:8787"})
            assert evil_host.status_code == 403
            evil_origin = await local.post(
                "/api/v1/pairing/pins", headers={"Origin": "https://evil.example"}
            )
            assert evil_origin.status_code == 403
            cross_site = await local.get("/api/v1/media", headers={"Sec-Fetch-Site": "cross-site"})
            assert cross_site.status_code == 403

            # Single-transaction atomic PIN exchange consumes PIN and creates device together
            pair_repo = PairingRepository(ctx.db)
            future = (datetime.now(UTC) + timedelta(seconds=300)).isoformat()
            pair_repo.create_pin(hash_secret("112233"), expires_at=future)
            exch = await lan.post(
                "/api/v1/pairing/exchange",
                json={"pin": "112233", "device_name": "TV 1"},
            )
            assert exch.status_code == 200
            # Re-using the same PIN fails cleanly
            replay = await lan.post(
                "/api/v1/pairing/exchange",
                json={"pin": "112233", "device_name": "TV 2"},
            )
            assert replay.status_code == 401

            # Rate limiting triggers 429 after 5 attempts from the same IP within window
            statuses = []
            for idx in range(4):
                res = await lan.post(
                    "/api/v1/pairing/exchange",
                    json={"pin": f"00000{idx}", "device_name": "Guesser"},
                )
                statuses.append(res.status_code)
            assert statuses[:3] == [401, 401, 401]
            assert statuses[3] == 429
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_trusted_proxy_downgrades_loopback_to_pairing_token_auth(tmp_path: Path) -> None:
    ctx = _make_context(
        tmp_path,
        public_url="https://hub.example.ts.net",
    )
    app = create_app(ctx, start_scheduler=False)
    try:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50040)),
                base_url="http://127.0.0.1:8787",
            ) as local_admin,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50041)),
                base_url="http://hub.example.ts.net",
                headers={"X-Forwarded-Proto": "https"},
            ) as proxy_browser,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50042)),
                base_url="http://127.0.0.1:8787",
            ) as local_unconfigured_host,
        ):
            # Direct loopback with loopback Host keeps host admin access.
            assert (await local_admin.get("/api/v1/media")).status_code == 200
            assert (await local_admin.get("/api/v1/pairing/session")).json() == {
                "authenticated": True,
                "mode": "loopback",
                "device": None,
            }

            # Configured trusted proxy Host downgrades the same loopback socket to remote auth.
            assert (await proxy_browser.get("/api/v1/media")).status_code == 401
            proxy_session = await proxy_browser.get("/api/v1/pairing/session")
            assert proxy_session.status_code == 200
            assert proxy_session.json() == {
                "authenticated": False,
                "mode": "unauthenticated",
                "device": None,
            }

            # Unconfigured non-loopback Host from loopback still fails DNS-rebinding 403.
            bad_host = await local_unconfigured_host.get(
                "/api/v1/media",
                headers={"Host": "unconfigured.example.ts.net"},
            )
            assert bad_host.status_code == 403
            assert bad_host.json()["detail"] == "Disallowed Host header for loopback access."

            # Malformed authority Host with userinfo must fail closed with 403.
            userinfo_host = await local_unconfigured_host.get(
                "/api/v1/media",
                headers={"Host": "hub.example.ts.net:443@evil.example"},
            )
            assert userinfo_host.status_code == 403

            # Forwarding headers on a loopback Host must fail closed (prevent misconfigured proxy bypass).
            for fwd_headers in (
                {"X-Forwarded-For": "203.0.113.10"},
                {"X-Forwarded-Proto": "https"},
                {"X-Forwarded-Host": "hub.example.ts.net"},
                {"Forwarded": "for=203.0.113.10"},
            ):
                fwd_res = await local_unconfigured_host.get("/api/v1/media", headers=fwd_headers)
                assert fwd_res.status_code == 403

            # Loopback DNS-rebinding check also protects /pairing/logout.
            logout_bad_host = await local_unconfigured_host.post(
                "/api/v1/pairing/logout",
                headers={"Host": "evil.example"},
            )
            assert logout_bad_host.status_code == 403

            # Loopback device listing exposes public_url; pin defaults to public_url.
            devices_res = await local_admin.get("/api/v1/pairing/devices")
            assert devices_res.status_code == 200
            assert devices_res.json() == {
                "devices": [],
                "public_url": "https://hub.example.ts.net",
            }

            pin_res = await local_admin.post("/api/v1/pairing/pins")
            assert pin_res.status_code == 200
            pin_body = pin_res.json()
            pin = pin_body["pin"]
            assert pin_body["pair_url"] == f"https://hub.example.ts.net/#pair={pin}"
            assert pin_body["qr_payload"]["hub_url"] == "https://hub.example.ts.net"

            explicit_res = await local_admin.post(
                "/api/v1/pairing/pins",
                json={"hub_url": "  https://custom.example.ts.net/  "},
            )
            assert explicit_res.status_code == 200
            explicit_body = explicit_res.json()
            assert explicit_body["pair_url"] == (
                f"https://custom.example.ts.net/#pair={explicit_body['pin']}"
            )
            assert explicit_body["qr_payload"]["hub_url"] == "https://custom.example.ts.net"

            invalid_pin_url = await local_admin.post(
                "/api/v1/pairing/pins",
                json={"hub_url": "https://hub.example.ts.net/?foo=bar"},
            )
            assert invalid_pin_url.status_code == 422

            # PIN exchange behind trusted proxy over HTTP + X-Forwarded-Proto: https
            # sets Secure; HttpOnly; SameSite=Lax cookie.
            exch = await proxy_browser.post(
                "/api/v1/pairing/exchange",
                json={"pin": pin, "device_name": "Living Room TV"},
            )
            assert exch.status_code == 200
            cookie_parts = _cookie_parts(exch.headers["set-cookie"])
            assert "secure" in cookie_parts
            assert "httponly" in cookie_parts
            assert "samesite=lax" in cookie_parts
            token = exch.json()["token"]
            device_id = exch.json()["device"]["id"]
            assert proxy_browser.cookies.get(PAIRING_COOKIE_NAME) == token
            # httpx won't resend a Secure cookie over http:// transport; pass it explicitly
            # to keep exercising the real http:// + X-Forwarded-Proto: https proxy hop.
            cookie_hdr = {"Cookie": f"{PAIRING_COOKIE_NAME}={token}"}

            paired_session = await proxy_browser.get(
                "/api/v1/pairing/session", headers=cookie_hdr
            )
            assert paired_session.status_code == 200
            paired_session_body = paired_session.json()
            assert paired_session_body["authenticated"] is True
            assert paired_session_body["mode"] == "paired"
            assert paired_session_body["device"]["id"] == device_id

            bearer = {"Authorization": f"Bearer {token}"}
            assert (await proxy_browser.get("/api/v1/media", headers=bearer)).status_code == 200

            # Loopback-only admin routes stay forbidden behind trusted proxy,
            # even with a valid cookie or Bearer token.
            for method, path in (
                ("GET", "/api/v1/pairing/devices"),
                ("POST", "/api/v1/pairing/pins"),
                ("POST", "/api/v1/sync/run"),
            ):
                cookie_res = await proxy_browser.request(method, path, headers=cookie_hdr)
                assert cookie_res.status_code == 403
                bearer_res = await proxy_browser.request(method, path, headers=bearer)
                assert bearer_res.status_code == 403

            # Cookie mutations enforce the public HTTPS origin (scheme + Host + port).
            for origin in (
                "http://hub.example.ts.net",
                "https://evil.example",
                "https://hub.example.ts.net:8443",
            ):
                csrf_res = await proxy_browser.post(
                    "/api/v1/events/refresh",
                    headers={**cookie_hdr, "Origin": origin},
                )
                assert csrf_res.status_code == 403
            good_origin = await proxy_browser.post(
                "/api/v1/events/refresh",
                headers={**cookie_hdr, "Origin": "https://hub.example.ts.net"},
            )
            assert good_origin.status_code == 200

            # Logout over trusted proxy enforces CSRF, clears cookie with Secure, and revokes device.
            bad_logout_csrf = await proxy_browser.post(
                "/api/v1/pairing/logout",
                headers={**cookie_hdr, "Origin": "https://evil.example"},
            )
            assert bad_logout_csrf.status_code == 403

            logout = await proxy_browser.post("/api/v1/pairing/logout", headers=cookie_hdr)
            assert logout.status_code == 200
            assert logout.json() == {
                "logged_out": True,
                "revoked_device_id": device_id,
            }
            clear_header = logout.headers.get("set-cookie", "")
            clear_parts = _cookie_parts(clear_header)
            assert PAIRING_COOKIE_NAME in clear_header
            assert "secure" in clear_parts
            assert "httponly" in clear_parts
            assert "samesite=lax" in clear_parts
            assert "max-age=0" in clear_header.lower() or "expires=" in clear_header.lower()
            assert (await proxy_browser.get("/api/v1/media", headers=cookie_hdr)).status_code == 401
            assert (
                await proxy_browser.get("/api/v1/pairing/session", headers=cookie_hdr)
            ).json() == {
                "authenticated": False,
                "mode": "unauthenticated",
                "device": None,
            }
            devices_after = (await local_admin.get("/api/v1/pairing/devices")).json()["devices"]
            assert devices_after[0]["revoked_at"] is not None
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_trusted_proxy_rate_limit_uses_rightmost_forwarded_ip(tmp_path: Path) -> None:
    ctx = _make_context(
        tmp_path,
        public_url="https://hub.example.ts.net",
        trusted_proxy_hosts="hub.example.ts.net",
    )
    app = create_app(ctx, start_scheduler=False)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50050)),
            base_url="http://hub.example.ts.net",
            headers={"X-Forwarded-Proto": "https"},
        ) as proxy:
            statuses = []
            for idx in range(6):
                res = await proxy.post(
                    "/api/v1/pairing/exchange",
                    json={"pin": f"00000{idx}", "device_name": "Phone"},
                    headers={"X-Forwarded-For": f"198.51.100.{idx + 1}, 203.0.113.50"},
                )
                statuses.append(res.status_code)
            assert statuses == [401, 401, 401, 401, 401, 429]

            other_rightmost = await proxy.post(
                "/api/v1/pairing/exchange",
                json={"pin": "000009", "device_name": "Phone"},
                headers={"X-Forwarded-For": "198.51.100.200, 203.0.113.51"},
            )
            assert other_rightmost.status_code == 401

            # Duplicate X-Forwarded-For headers must inspect the rightmost header value.
            dup_statuses = []
            for idx in range(6):
                res = await proxy.post(
                    "/api/v1/pairing/exchange",
                    json={"pin": f"10000{idx}", "device_name": "Phone"},
                    headers=[
                        ("X-Forwarded-For", f"198.51.100.{idx + 10}"),
                        ("X-Forwarded-For", "203.0.113.52"),
                    ],
                )
                dup_statuses.append(res.status_code)
            assert dup_statuses == [401, 401, 401, 401, 401, 429]

            # Invalid rightmost X-Forwarded-For entry must fall back to socket peer, not walk left.
            fallback_statuses = []
            for idx in range(6):
                res = await proxy.post(
                    "/api/v1/pairing/exchange",
                    json={"pin": f"20000{idx}", "device_name": "Phone"},
                    headers={"X-Forwarded-For": f"198.51.100.{idx + 30}, unknown"},
                )
                fallback_statuses.append(res.status_code)
            assert fallback_statuses == [401, 401, 401, 401, 401, 429]
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_non_loopback_peer_ignores_spoofed_xff_for_rate_limit(tmp_path: Path) -> None:
    ctx = _make_context(
        tmp_path,
        public_url="https://hub.example.ts.net",
    )
    app = create_app(ctx, start_scheduler=False)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("192.0.2.44", 50060)),
            base_url="http://192.0.2.10:8787",
        ) as lan:
            statuses = []
            for idx in range(6):
                res = await lan.post(
                    "/api/v1/pairing/exchange",
                    json={"pin": f"30000{idx}", "device_name": "LAN"},
                    headers={"X-Forwarded-For": f"198.51.100.{idx + 1}"},
                )
                statuses.append(res.status_code)
            assert statuses == [401, 401, 401, 401, 401, 429]
    finally:
        ctx.close()
