"""LAN PIN/QR pairing issuance, token exchange, device listing, and revocation routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from proton_photo_hub.api.auth import (
    PAIRING_COOKIE_NAME,
    extract_token_with_source,
    is_https_request,
    is_loopback_peer,
    require_loopback_only,
    validate_cookie_csrf,
    validate_loopback_headers,
)
from proton_photo_hub.api.context import get_hub_context
from proton_photo_hub.api.schemas import CreatePinRequest, ExchangePinRequest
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
    hub_url = (payload.hub_url if payload and payload.hub_url else str(request.base_url).rstrip("/"))
    issued = get_hub_context(request).pairing.create_pin(hub_url=hub_url)
    return {
        "pin": issued.pin,
        "expires_at": issued.expires_at,
        "qr_payload": issued.qr_payload,
    }


@router.post("/pairing/exchange")
def exchange_pairing_pin(
    payload: ExchangePinRequest, request: Request, response: Response
) -> dict[str, object]:
    pairing = get_hub_context(request).pairing
    client_ip = request.client.host if request.client else "unknown"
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
    client_host = request.client.host if request.client else None
    if is_loopback_peer(client_host):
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
    client_host = request.client.host if request.client else None
    token, source = extract_token_with_source(request)
    if not is_loopback_peer(client_host) and source == "cookie":
        validate_cookie_csrf(request)
    response.delete_cookie(PAIRING_COOKIE_NAME, path="/")
    revoked_device_id: int | None = None
    if not is_loopback_peer(client_host) and token:
        pairing = get_hub_context(request).pairing
        device = pairing.verify_token(token)
        if device is not None and pairing.revoke_device(device.id):
            revoked_device_id = device.id
    return {"logged_out": True, "revoked_device_id": revoked_device_id}


@router.get("/pairing/devices", dependencies=[Depends(require_loopback_only)])
def list_paired_devices(request: Request) -> dict[str, object]:
    devices = get_hub_context(request).pairing.list_devices()
    return {"devices": [_serialize_device(d) for d in devices]}


@router.post("/pairing/devices/{device_id}/revoke", dependencies=[Depends(require_loopback_only)])
def revoke_paired_device(device_id: int, request: Request) -> dict[str, object]:
    revoked = get_hub_context(request).pairing.revoke_device(device_id)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active paired device not found.",
        )
    return {"revoked": True, "id": device_id}
