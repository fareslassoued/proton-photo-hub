from pathlib import Path

import pytest
from pydantic import ValidationError

from proton_photo_hub.config import HubSettings


def test_default_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "HUB_DATA_DIR",
        "HUB_CACHE_MAX_BYTES",
        "HUB_SYNC_INTERVAL_MINUTES",
        "HUB_SYNC_RECONCILE_INTERVAL_HOURS",
        "HUB_ML_BACKEND",
        "HUB_FACE_MATCH_THRESHOLD",
        "HUB_FACE_MATCH_MARGIN",
        "HUB_FACE_MIN_CLUSTER_SIZE",
        "HUB_FACE_MAX_PROTOTYPES",
        "HUB_INDEX_VIDEO_THUMBNAILS",
        "HUB_EVENT_GAP_HOURS",
        "HUB_EVENT_MIN_ITEMS",
        "HUB_SOURCE_MODE",
        "HUB_HOST",
        "HUB_PORT",
        "HUB_PUBLIC_URL",
        "HUB_TRUSTED_PROXY_HOSTS",
        "HUB_PAIRING_PIN_TTL_SECONDS",
        "HUB_INDEX_MODEL_VERSION",
        "HUB_OCR_ENABLED",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = HubSettings(_env_file=None)

    assert settings.data_dir == Path("data")
    assert settings.cache_max_bytes == 2 * 1024**3
    assert settings.sync_interval_minutes == 15
    assert settings.sync_reconcile_interval_hours == 24
    assert settings.ml_backend == "real"
    assert settings.face_match_threshold == pytest.approx(0.62)
    assert settings.face_match_margin == pytest.approx(0.05)
    assert settings.face_min_cluster_size == 3
    assert settings.face_max_prototypes == 5
    assert settings.index_video_thumbnails is True
    assert settings.event_gap_hours == pytest.approx(12.0)
    assert settings.event_min_items == 3
    assert settings.source_mode == "proton"
    assert settings.host == "127.0.0.1"
    assert settings.port == 8787
    assert settings.public_url is None
    assert settings.trusted_proxy_hosts == ""
    assert settings.trusted_proxy_host_set == frozenset()
    assert settings.pairing_pin_ttl_seconds == 300
    assert settings.index_model_version == "embeddinggemma2-440m+buffalo_l"
    assert settings.ocr_enabled is False


def test_env_overrides_and_derived_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path / "hubdata"))
    monkeypatch.setenv("HUB_SOURCE_MODE", "local_folder")
    monkeypatch.setenv("HUB_ML_BACKEND", "stub")
    monkeypatch.setenv("HUB_CACHE_MAX_BYTES", "1048576")
    monkeypatch.setenv("HUB_LOCAL_FOLDER_PATH", str(tmp_path / "photos"))
    monkeypatch.setenv("HUB_SYNC_INTERVAL_MINUTES", "30")
    monkeypatch.setenv("HUB_SYNC_RECONCILE_INTERVAL_HOURS", "12")
    monkeypatch.setenv("HUB_PORT", "9000")
    monkeypatch.setenv("HUB_FACE_MAX_PROTOTYPES", "8")
    monkeypatch.setenv("HUB_INDEX_VIDEO_THUMBNAILS", "false")

    settings = HubSettings(_env_file=None)

    assert settings.source_mode == "local_folder"
    assert settings.ml_backend == "stub"
    assert settings.cache_max_bytes == 1048576
    assert settings.local_folder_path == tmp_path / "photos"
    assert settings.sync_interval_minutes == 30
    assert settings.sync_reconcile_interval_hours == 12
    assert settings.port == 9000
    assert settings.face_max_prototypes == 8
    assert settings.index_video_thumbnails is False
    assert settings.db_path == tmp_path / "hubdata" / "hub.sqlite"
    assert settings.thumbnails_dir == tmp_path / "hubdata" / "thumbnails"
    assert settings.face_crops_dir == tmp_path / "hubdata" / "thumbnails" / "faces"
    assert settings.originals_cache_dir == tmp_path / "hubdata" / "cache" / "originals"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("face_match_threshold", 0.0),
        ("face_match_threshold", 1.1),
        ("face_match_margin", -0.01),
        ("face_match_margin", 1.0),
        ("face_min_cluster_size", 1),
        ("face_max_prototypes", 0),
        ("face_max_prototypes", 21),
        ("sync_interval_minutes", 0),
        ("sync_reconcile_interval_hours", 0),
        ("cache_max_bytes", 0),
        ("event_gap_hours", 0.0),
        ("event_min_items", 0),
        ("port", 0),
        ("port", 70000),
    ],
)
def test_invalid_bounds_raise_validation_error(field: str, value: float) -> None:
    with pytest.raises(ValidationError):
        HubSettings(_env_file=None, **{field: value})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://hub.example.ts.net/", "https://hub.example.ts.net"),
        ("https://hub.example.ts.net///", "https://hub.example.ts.net"),
        ("http://hub.example.ts.net:8787", "http://hub.example.ts.net:8787"),
        ("  https://hub.example.ts.net  ", "https://hub.example.ts.net"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_public_url_normalization(
    monkeypatch: pytest.MonkeyPatch, raw: str | None, expected: str | None
) -> None:
    if raw is None:
        monkeypatch.delenv("HUB_PUBLIC_URL", raising=False)
    else:
        monkeypatch.setenv("HUB_PUBLIC_URL", raw)

    settings = HubSettings(_env_file=None)

    assert settings.public_url == expected


@pytest.mark.parametrize(
    "raw",
    [
        "ftp://hub.example.ts.net",
        "hub.example.ts.net",
        "https://",
        "https://hub.example.ts.net/?foo=bar",
        "https://hub.example.ts.net/#fragment",
        "https://hub.example.ts.net/path?foo=bar",
        "https://hub.example.ts.net/path#fragment",
        "https://hub.example.ts.net?",
        "https://hub.example.ts.net/#",
        "https://user:pass@hub.example.ts.net",
        "https://hub.example.ts.net:99999",
        "https://hub.example.ts.net:abc",
    ],
)
def test_public_url_rejects_invalid_values(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("HUB_PUBLIC_URL", raw)
    with pytest.raises(ValidationError):
        HubSettings(_env_file=None)


def test_trusted_proxy_hosts_parsing_and_loopback_exclusion() -> None:
    settings = HubSettings(
        _env_file=None,
        public_url="https://hub.example.ts.net/",
        trusted_proxy_hosts=(
            " Hub.Example.ts.net:443 , [2001:db8::10]:8787, "
            "localhost, 127.0.0.1:8787, [::1]:8787, other.example.ts.net:1234, ,"
        ),
    )

    assert settings.public_url == "https://hub.example.ts.net"
    assert settings.trusted_proxy_host_set == frozenset(
        {
            "hub.example.ts.net",
            "2001:db8::10",
            "other.example.ts.net",
        }
    )


def test_trusted_proxy_host_set_merges_public_url_hostname() -> None:
    settings = HubSettings(
        _env_file=None,
        public_url="https://photos.example.ts.net",
        trusted_proxy_hosts="proxy.example.ts.net",
    )

    assert settings.trusted_proxy_host_set == frozenset(
        {"photos.example.ts.net", "proxy.example.ts.net"}
    )


def test_trusted_proxy_host_set_excludes_loopback_literals() -> None:
    settings = HubSettings(
        _env_file=None,
        public_url="http://localhost:8787",
        trusted_proxy_hosts=(
            "localhost,127.0.0.1,127.0.0.2,::1,[::1]:8787,[0:0:0:0:0:0:0:1]:8787,"
            "hub.example.ts.net:443@evil.example,[::1]evil,[2001:0db8::10]:8787"
        ),
    )

    assert settings.trusted_proxy_host_set == frozenset({"2001:db8::10"})
