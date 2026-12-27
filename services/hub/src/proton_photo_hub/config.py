"""Typed configuration for Proton Photo Hub."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def _normalize_host_entry(raw: str) -> str:
    cleaned = raw.strip().lower()
    if not cleaned:
        return ""
    if cleaned.startswith("["):
        end = cleaned.find("]")
        if end != -1:
            return cleaned[1:end]
        return cleaned
    if cleaned.count(":") == 1:
        return cleaned.split(":", 1)[0]
    return cleaned


class HubSettings(BaseSettings):
    """Runtime settings loaded from environment variables prefixed with ``HUB_``."""

    model_config = SettingsConfigDict(
        env_prefix="HUB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_dir: Path = Path("data")
    cache_max_bytes: int = Field(default=2 * 1024**3, gt=0)
    sync_interval_minutes: int = Field(default=15, ge=1)
    sync_reconcile_interval_hours: int = Field(default=24, ge=1)

    source_mode: Literal["proton", "local_folder"] = "proton"
    local_folder_path: Path | None = None
    connector_url: str | None = None
    connector_secret: str | None = None

    ml_backend: Literal["real", "stub"] = "real"
    ml_device: Literal["auto", "cpu", "cuda"] = "auto"
    index_model_version: str = "embeddinggemma2-440m+buffalo_l"
    ocr_enabled: bool = False
    ocr_min_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    ocr_min_embed_chars: int = Field(default=12, ge=1)
    semantic_dim: int = Field(default=768, gt=0)
    face_dim: int = Field(default=512, gt=0)
    face_match_threshold: float = Field(default=0.62, gt=0.0, le=1.0)
    face_match_margin: float = Field(default=0.05, ge=0.0, lt=1.0)
    face_min_cluster_size: int = Field(default=3, ge=2)
    face_max_prototypes: int = Field(default=5, ge=1, le=20)
    index_video_thumbnails: bool = True
    detect_video_faces: bool = True
    index_batch_size: int = Field(default=8, ge=1, le=64)

    event_gap_hours: float = Field(default=12.0, gt=0.0)
    event_min_items: int = Field(default=3, ge=1)

    host: str = "127.0.0.1"
    port: int = Field(default=8787, ge=1, le=65535)
    public_url: str | None = None
    trusted_proxy_hosts: str = ""
    pairing_pin_ttl_seconds: int = Field(default=300, ge=30)

    @field_validator("public_url", mode="before")
    @classmethod
    def _normalize_public_url(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if not cleaned:
            return None
        parsed = urlsplit(cleaned)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("HUB_PUBLIC_URL must be an http(s) URL with a hostname")
        if parsed.query or parsed.fragment:
            raise ValueError("HUB_PUBLIC_URL must not include a query string or fragment")
        return cleaned.rstrip("/")

    @property
    def trusted_proxy_host_set(self) -> frozenset[str]:
        hosts: set[str] = set()
        for entry in self.trusted_proxy_hosts.split(","):
            host = _normalize_host_entry(entry)
            if host:
                hosts.add(host)
        if self.public_url:
            public_host = (urlsplit(self.public_url).hostname or "").strip().lower()
            if public_host:
                hosts.add(public_host)
        return frozenset(hosts - _LOOPBACK_HOSTS)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "hub.sqlite"

    @property
    def thumbnails_dir(self) -> Path:
        return self.data_dir / "thumbnails"

    @property
    def face_crops_dir(self) -> Path:
        return self.data_dir / "thumbnails" / "faces"

    @property
    def originals_cache_dir(self) -> Path:
        return self.data_dir / "cache" / "originals"
