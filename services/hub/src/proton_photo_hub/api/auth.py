"""Direct-socket loopback trust, DNS-rebinding guards, rate limiting, and LAN pairing."""

from __future__ import annotations

import hashlib
import ipaddress
import math
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlparse, urlsplit

from fastapi import HTTPException, Request, status

from proton_photo_hub.config import is_loopback_hostname, parse_authority_host
from proton_photo_hub.db import Database
from proton_photo_hub.db.models import PairedDeviceRecord
from proton_photo_hub.db.repositories import PairingRepository

ALLOWED_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
PAIRING_COOKIE_NAME = "pph_pairing_token"
_PROXY_FORWARDING_HEADERS = (
    "x-forwarded-for",
    "x-forwarded-proto",
    "x-forwarded-host",
    "forwarded",
)


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def is_loopback_peer(client_host: str | None) -> bool:
    """Inspect only the direct socket IP; never trust forwarding headers or 'testclient'."""
    if not client_host:
        return False
    try:
        return ipaddress.ip_address(client_host).is_loopback
    except ValueError:
        return False


def _single_host_header(request: Request) -> str | None:
    headers = request.headers.getlist("host")
    if len(headers) != 1:
        return None
    return headers[0]


def is_trusted_proxy_request(request: Request) -> bool:
    client_host = request.client.host if request.client else None
    if not is_loopback_peer(client_host):
        return False
    raw_host = _single_host_header(request)
    if not raw_host:
        return False
    hostname = parse_authority_host(raw_host)
    if not hostname or is_loopback_hostname(hostname):
        return False
    settings = request.app.state.context.settings
    return hostname in settings.trusted_proxy_host_set


def is_direct_loopback_request(request: Request) -> bool:
    client_host = request.client.host if request.client else None
    return is_loopback_peer(client_host) and not is_trusted_proxy_request(request)


def get_rate_limit_client_ip(request: Request) -> str:
    client_host = request.client.host if request.client else None
    fallback = client_host or "unknown"
    if not is_trusted_proxy_request(request):
        return fallback
    entries = [
        part.strip()
        for hdr in request.headers.getlist("x-forwarded-for")
        for part in hdr.split(",")
        if part.strip()
    ]
    if not entries:
        return fallback
    try:
        return str(ipaddress.ip_address(entries[-1]))
    except ValueError:
        return fallback


def is_https_request(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    protos = [
        part.strip().lower()
        for hdr in request.headers.getlist("x-forwarded-proto")
        for part in hdr.split(",")
        if part.strip()
    ]
    return bool(protos) and protos[-1] == "https"


def validate_loopback_headers(request: Request) -> None:
    """Guard loopback auto-trust against browser DNS-rebinding, proxy misconfig, and CSRF."""
    host_headers = request.headers.getlist("host")
    if len(host_headers) > 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Multiple Host headers are not allowed on loopback endpoints.",
        )
    if host_headers:
        hostname = parse_authority_host(host_headers[0])
        if not hostname or hostname not in ALLOWED_LOOPBACK_HOSTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Disallowed Host header for loopback access.",
            )
    if any(
        value.strip()
        for hdr in _PROXY_FORWARDING_HEADERS
        for value in request.headers.getlist(hdr)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forwarded requests must use a configured trusted proxy host.",
        )
    origin_header = request.headers.get("origin")
    if origin_header:
        parsed_origin = urlparse(origin_header)
        origin_host = (parsed_origin.hostname or "").lower()
        if origin_host not in ALLOWED_LOOPBACK_HOSTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin requests are not allowed on loopback endpoints.",
            )
    sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-site requests are not allowed on loopback endpoints.",
        )


class PairingRateLimiter:
    """Thread-safe sliding-window rate limiter protecting the 6-digit PIN exchange endpoint."""

    def __init__(
        self,
        *,
        max_per_ip: int = 5,
        max_global: int = 20,
        window_seconds: float = 60.0,
    ) -> None:
        self.max_per_ip = max_per_ip
        self.max_global = max_global
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._ip_hits: dict[str, deque[float]] = {}
        self._global_hits: deque[float] = deque()

    def _prune(self, bucket: deque[float], cutoff: float) -> None:
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def check_and_record(self, client_ip: str) -> int | None:
        """Record an attempt; return ``Retry-After`` seconds if blocked, else ``None``."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            self._prune(self._global_hits, cutoff)
            bucket = self._ip_hits.setdefault(client_ip, deque())
            self._prune(bucket, cutoff)

            if len(bucket) >= self.max_per_ip:
                retry_after = max(1, math.ceil(self.window_seconds - (now - bucket[0])))
                return retry_after
            if len(self._global_hits) >= self.max_global:
                retry_after = max(1, math.ceil(self.window_seconds - (now - self._global_hits[0])))
                return retry_after

            bucket.append(now)
            self._global_hits.append(now)
            return None


@dataclass(frozen=True)
class PinIssuance:
    pin: str
    expires_at: str
    qr_payload: dict[str, str]


@dataclass(frozen=True)
class TokenIssuance:
    token: str
    device: PairedDeviceRecord


class PairingService:
    """Manages short-lived single-use 6-digit PINs and revocable Bearer Pairing Tokens."""

    def __init__(
        self,
        *,
        db: Database,
        pin_ttl_seconds: int = 300,
        rate_limiter: PairingRateLimiter | None = None,
    ) -> None:
        self._repo = PairingRepository(db)
        self.pin_ttl_seconds = pin_ttl_seconds
        self.rate_limiter = rate_limiter or PairingRateLimiter()

    def create_pin(self, *, hub_url: str) -> PinIssuance:
        pin = f"{secrets.randbelow(1_000_000):06d}"
        expires_at = (datetime.now(UTC) + timedelta(seconds=self.pin_ttl_seconds)).isoformat()
        self._repo.create_pin(hash_secret(pin), expires_at=expires_at)
        return PinIssuance(
            pin=pin,
            expires_at=expires_at,
            qr_payload={
                "hub_url": hub_url,
                "pin": pin,
                "expires_at": expires_at,
            },
        )

    def exchange_pin(self, *, pin: str, device_name: str) -> TokenIssuance | None:
        cleaned_pin = pin.strip()
        cleaned_name = device_name.strip()
        if len(cleaned_pin) != 6 or not cleaned_pin.isdigit() or not cleaned_name:
            return None
        now_iso = datetime.now(UTC).isoformat()
        raw_token = secrets.token_urlsafe(32)
        device = self._repo.exchange_pin_atomically(
            hash_secret(cleaned_pin),
            now_iso=now_iso,
            device_name=cleaned_name,
            token_hash=hash_secret(raw_token),
        )
        if device is None:
            return None
        return TokenIssuance(token=raw_token, device=device)

    def verify_token(self, token: str) -> PairedDeviceRecord | None:
        if not token:
            return None
        device = self._repo.get_active_device_by_token_hash(hash_secret(token))
        if device is None:
            return None
        self._repo.touch_device(device.id)
        return device

    def list_devices(self) -> list[PairedDeviceRecord]:
        return self._repo.list_devices()

    def revoke_device(self, device_id: int) -> bool:
        return self._repo.revoke_device(device_id)


def extract_token_with_source(
    request: Request,
) -> tuple[str | None, Literal["bearer", "cookie"] | None]:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
        if candidate:
            return candidate, "bearer"
    cookie_token = request.cookies.get(PAIRING_COOKIE_NAME, "").strip()
    if cookie_token:
        return cookie_token, "cookie"
    return None, None


def _effective_port(scheme: str, explicit_port: int | None) -> int | None:
    if explicit_port is not None:
        return explicit_port
    if scheme == "https":
        return 443
    if scheme == "http":
        return 80
    return None


def validate_cookie_csrf(request: Request) -> None:
    sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
    origin_header = request.headers.get("origin")
    if sec_fetch_site == "cross-site":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-site requests are not allowed for cookie-authenticated sessions.",
        )
    if sec_fetch_site == "same-site" and not origin_header:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Same-site requests without an Origin header are not allowed for cookie-authenticated sessions.",
        )
    if not origin_header:
        return
    host_headers = request.headers.getlist("host")
    if len(host_headers) > 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Multiple Host headers are not allowed for cookie-authenticated requests.",
        )
    try:
        parsed_origin = urlparse(origin_header)
        origin_scheme = (parsed_origin.scheme or "").lower()
        origin_host = parse_authority_host(parsed_origin.hostname or "") or ""
        origin_port = _effective_port(origin_scheme, parsed_origin.port)
        raw_host = host_headers[0] if host_headers else request.url.netloc
        req_host = parse_authority_host(raw_host) or ""
        parsed_host = urlsplit(f"//{raw_host}")
        req_scheme = "https" if is_https_request(request) else (request.url.scheme or "http").lower()
        req_port = _effective_port(req_scheme, parsed_host.port)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Origin or Host header.",
        ) from exc
    if (
        not origin_host
        or not req_host
        or origin_scheme != req_scheme
        or origin_host != req_host
        or origin_port != req_port
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origin does not match the hub host for cookie-authenticated requests.",
        )


def require_loopback_only(request: Request) -> None:
    if not is_direct_loopback_request(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This action is allowed only from the host PC loopback interface.",
        )
    validate_loopback_headers(request)


def _verify_hub_access(request: Request) -> None:
    if is_direct_loopback_request(request):
        validate_loopback_headers(request)
        return
    token, source = extract_token_with_source(request)
    if source == "cookie" and request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
        validate_cookie_csrf(request)
    pairing: PairingService = request.app.state.context.pairing
    if not token or pairing.verify_token(token) is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid Pairing Token required for LAN access.",
        )


def require_hub_access(request: Request) -> None:
    _verify_hub_access(request)


def require_hub_media_access(request: Request) -> None:
    _verify_hub_access(request)
