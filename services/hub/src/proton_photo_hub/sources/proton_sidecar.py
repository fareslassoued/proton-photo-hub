"""HTTP client adapter talking to the isolated TypeScript Proton Connector sidecar."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import BinaryIO, Self
from urllib.parse import quote

import httpx

from proton_photo_hub.sources.base import SourceMediaItem, ThumbnailData, TimelinePage

RETRYABLE_STATUS_CODES = {429, 502, 503, 504}


class SidecarRequestError(RuntimeError):
    """Structured error carrying the sidecar HTTP status code, detail text, and error code."""

    def __init__(self, status_code: int, detail: str, *, code: str | None = None) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _raise_for_sidecar_error(response: httpx.Response) -> None:
    if not response.is_error:
        return
    detail = f"Connector returned HTTP {response.status_code}"
    code: str | None = None
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        raw_error = payload.get("error") or payload.get("detail")
        if isinstance(raw_error, str) and raw_error.strip():
            detail = raw_error.strip()
        raw_code = payload.get("code")
        if isinstance(raw_code, str) and raw_code.strip():
            code = raw_code.strip()
    else:
        raw_text = response.text.strip()[:300]
        if raw_text:
            detail = raw_text
    raise SidecarRequestError(response.status_code, detail, code=code)


class _HttpxStreamingReader:
    """Lazy byte-stream wrapper over an open ``httpx`` streaming response."""

    def __init__(self, stream_cm: object, response: httpx.Response) -> None:
        self._stream_cm = stream_cm
        self._response = response
        self._chunks: Iterator[bytes] = response.iter_bytes(chunk_size=None)
        self._buffer = bytearray()
        self._closed = False

    def read(self, size: int = -1) -> bytes:
        if self._closed:
            return b""
        if size == 0:
            return b""
        if size < 0:
            parts = [bytes(self._buffer)] if self._buffer else []
            self._buffer.clear()
            parts.extend(self._chunks)
            return b"".join(parts)
        while len(self._buffer) < size:
            try:
                chunk = next(self._chunks)
            except StopIteration:
                break
            if chunk:
                self._buffer.extend(chunk)
        if not self._buffer:
            return b""
        out = bytes(self._buffer[:size])
        del self._buffer[:size]
        return out

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stream_cm.__exit__(None, None, None)  # type: ignore[attr-defined]


class ProtonSidecarSource:
    """Read-only MediaSource backed by the loopback TypeScript Proton Connector."""

    source_key = "proton"

    def __init__(
        self,
        *,
        base_url: str,
        secret: str,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 3,
        backoff_seconds: float = 0.5,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not secret:
            raise ValueError("Proton connector secret must not be empty")
        self.base_url = base_url.rstrip("/")
        self._secret = secret
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._stream_timeout = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"X-Connector-Secret": secret},
            transport=transport,
            timeout=timeout_seconds,
        )

    def _request(self, method: str, path: str, **kwargs: object) -> httpx.Response:
        last_response: httpx.Response | None = None
        for attempt in range(self._max_retries):
            try:
                response = self._client.request(method, path, **kwargs)
            except httpx.RequestError as exc:
                if attempt == self._max_retries - 1:
                    raise SidecarRequestError(
                        503,
                        f"Proton connector unreachable: {exc}",
                        code="connector_unreachable",
                    ) from exc
                if self._backoff_seconds > 0:
                    time.sleep(self._backoff_seconds * (2**attempt))
                continue
            if response.status_code not in RETRYABLE_STATUS_CODES or attempt == self._max_retries - 1:
                return response
            last_response = response
            if self._backoff_seconds > 0:
                time.sleep(self._backoff_seconds * (2**attempt))
        assert last_response is not None
        return last_response

    def get_auth_status(self) -> dict[str, object]:
        response = self._request("GET", "/auth/status")
        _raise_for_sidecar_error(response)
        return response.json()

    def start_login(self) -> dict[str, object]:
        response = self._request("POST", "/auth/login")
        _raise_for_sidecar_error(response)
        return response.json()

    def sync_timeline(self, cursor: str | None, limit: int) -> TimelinePage:
        response = self._request(
            "POST",
            "/sync/timeline",
            json={"cursor": cursor, "limit": limit},
        )
        _raise_for_sidecar_error(response)
        data = response.json()
        items = [
            SourceMediaItem(
                uid=str(raw["uid"]),
                media_type=raw["media_type"],
                filename=str(raw["filename"]),
                mime_type=raw.get("mime_type"),
                size_bytes=raw.get("size_bytes"),
                width=raw.get("width"),
                height=raw.get("height"),
                duration_seconds=raw.get("duration_seconds"),
                camera_model=raw.get("camera_model"),
                latitude=raw.get("latitude"),
                longitude=raw.get("longitude"),
                tags=tuple(str(t) for t in (raw.get("tags") or ())),
                captured_at=str(raw["captured_at"]),
            )
            for raw in data.get("items", [])
        ]
        return TimelinePage(
            items=items,
            next_cursor=data.get("next_cursor"),
            has_more=bool(data.get("has_more", False)),
            all_known_uids=data.get("all_known_uids"),
        )

    def fetch_thumbnail(self, uid: str) -> ThumbnailData | None:
        encoded = quote(uid, safe="")
        response = self._request("GET", f"/media/{encoded}/thumbnail")
        if response.status_code == 404:
            return None
        _raise_for_sidecar_error(response)
        return ThumbnailData(
            bytes=response.content,
            content_type=response.headers.get("content-type", "image/webp"),
            variant=response.headers.get("x-thumbnail-variant", "type1"),  # type: ignore[arg-type]
        )

    def open_original(self, uid: str) -> BinaryIO:
        encoded = quote(uid, safe="")
        for attempt in range(self._max_retries):
            stream_cm = self._client.stream(
                "GET",
                f"/media/{encoded}/original",
                timeout=self._stream_timeout,
            )
            try:
                response = stream_cm.__enter__()
            except httpx.RequestError as exc:
                if attempt == self._max_retries - 1:
                    raise SidecarRequestError(
                        503,
                        f"Proton connector unreachable: {exc}",
                        code="connector_unreachable",
                    ) from exc
                if self._backoff_seconds > 0:
                    time.sleep(self._backoff_seconds * (2**attempt))
                continue
            if response.status_code in RETRYABLE_STATUS_CODES and attempt < self._max_retries - 1:
                stream_cm.__exit__(None, None, None)
                if self._backoff_seconds > 0:
                    time.sleep(self._backoff_seconds * (2**attempt))
                continue
            if response.status_code == 404:
                stream_cm.__exit__(None, None, None)
                raise FileNotFoundError(f"Media item not found: {uid}")
            try:
                if response.is_error:
                    response.read()
                _raise_for_sidecar_error(response)
            except BaseException:
                stream_cm.__exit__(None, None, None)
                raise
            return _HttpxStreamingReader(stream_cm, response)  # type: ignore[return-value]
        raise RuntimeError(f"Failed to stream original media for {uid}")

    def close(self) -> None:
        self._client.close()
