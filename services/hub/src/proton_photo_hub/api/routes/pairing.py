"""LAN PIN/QR pairing issuance, token exchange, device listing, and revocation routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from proton_photo_hub.api.auth import (
    PAIRING_COOKIE_NAME,
    extract_token_with_source,
    get_rate_limit_client_ip,
    is_direct_loopback_request,
    is_https_request,
    require_loopback_only,
    validate_cookie_csrf,
    validate_loopback_headers,
)
from proton_photo_hub.api.context import get_hub_context
from proton_photo_hub.api.schemas import CreatePinRequest, ExchangePinRequest
from proton_photo_hub.config import normalize_public_url
from proton_photo_hub.db.models import PairedDeviceRecord

router = APIRouter(tags=["pairing"])


def _serialize_device(device: PairedDeviceRecord) -> dict[str, object]:
    return {
        "id": device.id,
        "name": device.name,
        "created_at": device.created_at,
        "last_used_at": device.last_used_at,
        "revoked_at": device.revoked_at,
        "active": device.revoked_at is None,
    }


@router.post("/pairing/pins", dependencies=[Depends(require_loopback_only)])
def create_pairing_pin(
    request: Request, payload: CreatePinRequest | None = None
) -> dict[str, object]:
    ctx = get_hub_context(request)
    explicit_url: str | None = None
    if payload and payload.hub_url and payload.hub_url.strip():
        try:
            explicit_url = normalize_public_url(payload.hub_url)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
    hub_url = (
        explicit_url or ctx.settings.public_url or str(request.base_url).rstrip("/")
    ).rstrip("/")
    issued = ctx.pairing.create_pin(hub_url=hub_url)
    return {
        "pin": issued.pin,
        "expires_at": issued.expires_at,
        "pair_url": f"{hub_url}/#pair={issued.pin}",
        "qr_payload": issued.qr_payload,
    }


@router.post("/pairing/exchange")
def exchange_pairing_pin(
    payload: ExchangePinRequest, request: Request, response: Response
) -> dict[str, object]:
    pairing = get_hub_context(request).pairing
    client_ip = get_rate_limit_client_ip(request)
    retry_after = pairing.rate_limiter.check_and_record(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many pairing attempts. Retry later.",
            headers={"Retry-After": str(retry_after)},
        )
    issued = pairing.exchange_pin(
        pin=payload.pin,
        device_name=payload.device_name,
    )
    if issued is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or already-used pairing PIN.",
        )
    response.set_cookie(
        key=PAIRING_COOKIE_NAME,
        value=issued.token,
        httponly=True,
        samesite="lax",
        secure=is_https_request(request),
        path="/",
        max_age=365 * 24 * 3600,
    )
    return {
        "token": issued.token,
        "device": _serialize_device(issued.device),
    }


@router.get("/pairing/session")
def pairing_session(request: Request) -> dict[str, object]:
    if is_direct_loopback_request(request):
        validate_loopback_headers(request)
        return {"authenticated": True, "mode": "loopback", "device": None}
    token, _source = extract_token_with_source(request)
    if token:
        device = get_hub_context(request).pairing.verify_token(token)
        if device is not None:
            return {
                "authenticated": True,
                "mode": "paired",
                "device": _serialize_device(device),
            }
    return {"authenticated": False, "mode": "unauthenticated", "device": None}


@router.post("/pairing/logout")
def pairing_logout(request: Request, response: Response) -> dict[str, object]:
    direct_loopback = is_direct_loopback_request(request)
    if direct_loopback:
        validate_loopback_headers(request)
    token, source = extract_token_with_source(request)
    if not direct_loopback and source == "cookie":
        validate_cookie_csrf(request)
    response.delete_cookie(
        PAIRING_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https_request(request),
    )
    revoked_device_id: int | None = None
    if not direct_loopback and token:
        pairing = get_hub_context(request).pairing
        device = pairing.verify_token(token)
        if device is not None and pairing.revoke_device(device.id):
            revoked_device_id = device.id
    return {"logged_out": True, "revoked_device_id": revoked_device_id}


@router.get("/pairing/devices", dependencies=[Depends(require_loopback_only)])
def list_paired_devices(request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    devices = ctx.pairing.list_devices()
    return {
        "devices": [_serialize_device(d) for d in devices],
        "public_url": ctx.settings.public_url,
    }


@router.post("/pairing/devices/{device_id}/revoke", dependencies=[Depends(require_loopback_only)])
def revoke_paired_device(device_id: int, request: Request) -> dict[str, object]:
    revoked = get_hub_context(request).pairing.revoke_device(device_id)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active paired device not found.",
        )
    return {"revoked": True, "id": device_id}
