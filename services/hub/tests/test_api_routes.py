from __future__ import annotations

from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

from proton_photo_hub.api.app import create_app
from proton_photo_hub.api.context import HubContext
from proton_photo_hub.config import HubSettings
from proton_photo_hub.ml.faces import DetectedFace, StubFaceAnalyzer


def _basis(dim: int, *weights: tuple[int, float]) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    for idx, val in weights:
        vec[idx] = val
    return vec / np.linalg.norm(vec)


@pytest.mark.asyncio
async def test_api_routes_cover_sync_media_search_people_grouping_and_openapi(
    tmp_path: Path,
) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    Image.new("RGB", (120, 120), color=(20, 130, 210)).save(photos / "f1.jpg", format="JPEG")
    Image.new("RGB", (120, 120), color=(40, 150, 200)).save(photos / "f2.jpg", format="JPEG")
    Image.new("RGB", (120, 120), color=(60, 170, 190)).save(photos / "f3.jpg", format="JPEG")
    Image.new("RGB", (120, 120), color=(90, 90, 90)).save(photos / "solo.jpg", format="JPEG")

    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
        event_gap_hours=12.0,
        event_min_items=3,
    )
    ctx = HubContext.from_settings(settings)
    # Configure deterministic faces keyed by thumbnail filename? LocalFolder hashes UID,
    # so wire a custom face analyzer that returns faces for every photo except solo.
    family_vec = _basis(512, (0, 1.0))
    solo_vec = _basis(512, (5, 1.0))

    class _MappingFaceAnalyzer(StubFaceAnalyzer):
        def __init__(self) -> None:
            super().__init__()
            self._calls = 0

        def detect_faces(self, image_path: Path) -> list[DetectedFace]:
            self._calls += 1
            if self._calls <= 3:
                return [DetectedFace((0.1, 0.1, 0.3, 0.3), 0.99, family_vec)]
            return [DetectedFace((0.2, 0.2, 0.3, 0.3), 0.97, solo_vec)]

    ctx.indexer._face_analyzer = _MappingFaceAnalyzer()
    app = create_app(ctx, start_scheduler=False)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 51000)),
            base_url="http://127.0.0.1:8787",
        ) as client:
            assert (await client.get("/api/v1/health")).json()["status"] == "ok"
            assert (await client.get("/api/v1/auth/status")).json()["authenticated"] is True
            assert (await client.post("/api/v1/auth/login")).status_code == 200

            sync_res = await client.post("/api/v1/sync/run")
            assert sync_res.status_code == 200
            body = sync_res.json()
            assert body["sync"]["synced_count"] == 4
            assert body["sync"]["mode"] == "full"
            assert body["index"]["indexed"] == 4

            status_res = await client.get("/api/v1/sync/status")
            assert status_res.status_code == 200
            status_body = status_res.json()
            assert status_body["last_full_sync_at"] is not None
            assert status_body["reconcile_interval_hours"] == 24

            full_run = await client.post("/api/v1/sync/run?full=true")
            assert full_run.status_code == 200
            assert full_run.json()["sync"]["mode"] == "full"
            assert (await client.get("/api/v1/cache/stats")).json()["max_bytes"] == 2 * 1024**3
            ocr_st = await client.get("/api/v1/ocr/status")
            assert ocr_st.status_code == 200
            assert ocr_st.json()["total_photos"] == 4
            ocr_run = await client.post("/api/v1/ocr/run?limit=10")
            assert ocr_run.status_code == 200
            assert "ocr" in ocr_run.json()

            media_list = (await client.get("/api/v1/media")).json()
            assert media_list["total"] == 4
            first_uid = media_list["items"][0]["uid"]

            detail = (await client.get(f"/api/v1/media/{first_uid}")).json()
            assert detail["uid"] == first_uid
            assert len(detail["faces"]) == 1
            assert "proton_tags" in detail
            assert "ocr_status" in detail
            assert detail["original_cached"] is False

            thumb = await client.get(f"/api/v1/media/{first_uid}/thumbnail")
            assert thumb.status_code == 200
            assert thumb.headers["content-type"] == "image/webp"

            orig = await client.get(f"/api/v1/media/{first_uid}/original")
            assert orig.status_code == 200
            assert orig.headers.get("x-cache-status") == "MISS"
            assert orig.headers.get("accept-ranges") == "none"
            assert len(orig.content) > 0

            detail_cached = (await client.get(f"/api/v1/media/{first_uid}")).json()
            assert detail_cached["original_cached"] is True

            orig_hit = await client.get(f"/api/v1/media/{first_uid}/original")
            assert orig_hit.status_code == 200
            assert orig_hit.headers.get("x-cache-status") == "HIT"
            assert orig_hit.headers.get("accept-ranges") == "bytes"
            assert len(orig_hit.content) > 0

            orig_range = await client.get(
                f"/api/v1/media/{first_uid}/original",
                headers={"Range": "bytes=0-15"},
            )
            assert orig_range.status_code == 206
            assert orig_range.headers.get("x-cache-status") == "HIT"
            assert orig_range.headers.get("accept-ranges") == "bytes"
            assert orig_range.headers.get("content-range", "").startswith("bytes 0-15/")
            assert len(orig_range.content) == 16
            assert orig_range.content == orig_hit.content[:16]

            # People + face crop + naming + direct tagging
            people_view = (await client.get("/api/v1/people")).json()
            assert len(people_view["unnamed_clusters"]) == 1
            cluster_id = people_view["unnamed_clusters"][0]["id"]
            sample_det_id = people_view["unnamed_clusters"][0]["sample_detection_ids"][0]

            crop = await client.get(f"/api/v1/faces/{sample_det_id}/crop")
            assert crop.status_code == 200
            assert crop.headers["content-type"] == "image/webp"

            named = await client.post(
                f"/api/v1/clusters/{cluster_id}/name",
                json={"name": "Leo"},
            )
            assert named.status_code == 200
            assert named.json()["name"] == "Leo"

            # Direct tag an unclustered face on the item with no cluster
            all_details = [
                (await client.get(f"/api/v1/media/{item['uid']}")).json()
                for item in media_list["items"]
            ]
            unclustered_det = next(
                f["id"] for d in all_details for f in d["faces"] if f["person_id"] is None
            )
            tagged = await client.post(
                f"/api/v1/faces/{unclustered_det}/tag",
                json={"person_name": "Uncle Bob"},
            )
            assert tagged.status_code == 200
            assert tagged.json()["name"] == "Uncle Bob"

            # Hybrid search
            search = (await client.get("/api/v1/search?q=Leo")).json()
            assert search["total"] == 3
            assert search["parsed"]["person_names"] == ["Leo"]

            # Person aliases: add, conflict 409, search by alias, delete
            leo_id = named.json()["id"]
            added_alias = await client.post(
                f"/api/v1/people/{leo_id}/aliases",
                json={"alias": "Kiddo"},
            )
            assert added_alias.status_code == 200
            alias_list = added_alias.json()["aliases"]
            assert len(alias_list) == 1
            assert alias_list[0]["alias"] == "Kiddo"
            alias_id = alias_list[0]["id"]

            clash = await client.post(
                f"/api/v1/people/{leo_id}/aliases",
                json={"alias": "kiddo"},
            )
            assert clash.status_code == 409

            alias_search = (await client.get("/api/v1/search?q=Kiddo")).json()
            assert alias_search["total"] == 3
            assert alias_search["parsed"]["person_names"] == ["Kiddo"]

            removed_alias = await client.delete(
                f"/api/v1/people/{leo_id}/aliases/{alias_id}"
            )
            assert removed_alias.status_code == 200
            assert removed_alias.json()["aliases"] == []

            # Manual & Smart Collections
            manual = (
                await client.post(
                    "/api/v1/collections",
                    json={"name": "Favs", "kind": "manual"},
                )
            ).json()
            assert (
                await client.post(
                    f"/api/v1/collections/{manual['id']}/items",
                    json={"media_id": detail["id"]},
                )
            ).status_code == 200
            assert len((await client.get(f"/api/v1/collections/{manual['id']}/items")).json()["items"]) == 1

            smart = (
                await client.post(
                    "/api/v1/collections",
                    json={"name": "Leo Smart", "kind": "smart", "smart_query": "Leo"},
                )
            ).json()
            assert len((await client.get(f"/api/v1/collections/{smart['id']}/items")).json()["items"]) == 3

            assert (
                await client.patch(
                    f"/api/v1/collections/{manual['id']}",
                    json={"name": "Best Shots"},
                )
            ).json()["name"] == "Best Shots"
            assert (
                await client.delete(
                    f"/api/v1/collections/{manual['id']}/items/{detail['id']}"
                )
            ).status_code == 200
            assert (
                await client.delete(f"/api/v1/collections/{manual['id']}")
            ).status_code == 200

            # Events
            events_body = (await client.get("/api/v1/events")).json()
            events = events_body["events"]
            assert len(events) == 1
            assert events_body["total"] == 1
            assert events_body["limit"] == 40
            assert events_body["offset"] == 0
            assert events_body["years"] == [int(events[0]["start_at"][:4])]
            assert events[0]["cover_thumbnail_url"].startswith("/api/v1/media/")
            assert events[0]["cover_thumbnail_url"].endswith("/thumbnail")
            evt_id = events[0]["id"]
            renamed = (
                await client.patch(f"/api/v1/events/{evt_id}", json={"title": "Family Day"})
            ).json()
            assert renamed["custom_title"] == "Family Day"
            assert len((await client.get(f"/api/v1/events/{evt_id}/items")).json()["items"]) == 4

            # OpenAPI export validation
            schema = app.openapi()
            assert schema["openapi"].startswith("3.")
            for required_path in (
                "/api/v1/health",
                "/api/v1/search",
                "/api/v1/people",
                "/api/v1/faces/{detection_id}/crop",
                "/api/v1/faces/{detection_id}/tag",
                "/api/v1/collections",
                "/api/v1/events",
                "/api/v1/pairing/pins",
                "/api/v1/pairing/exchange",
            ):
                assert required_path in schema["paths"]
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_events_api_paginates_filters_by_year_and_title_and_includes_cover_thumbnails(
    tmp_path: Path,
) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
        event_gap_hours=12.0,
        event_min_items=3,
    )
    ctx = HubContext.from_settings(settings)
    app = create_app(ctx, start_scheduler=False)
    try:
        for uid, ts in [
            ("a1", "2025-05-01T09:00:00+00:00"),
            ("a2", "2025-05-01T10:00:00+00:00"),
            ("a3", "2025-05-01T11:00:00+00:00"),
            ("b1", "2024-06-08T09:00:00+00:00"),
            ("b2", "2024-06-08T10:00:00+00:00"),
            ("b3", "2024-06-08T11:00:00+00:00"),
        ]:
            ctx.media_repo.upsert(
                uid=uid,
                media_type="photo",
                filename=f"{uid}.jpg",
                captured_at=ts,
            )
        refreshed = ctx.event_service.refresh_events()
        assert len(refreshed) == 2
        lake = next(e for e in refreshed if e.start_at.startswith("2024"))
        ctx.event_service.rename_event(lake.id, "Lake Weekend")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 52000)),
            base_url="http://127.0.0.1:8787",
        ) as client:
            page_one = (await client.get("/api/v1/events?limit=1&offset=0")).json()
            assert page_one["total"] == 2
            assert page_one["limit"] == 1
            assert page_one["offset"] == 0
            assert page_one["years"] == [2025, 2024]
            assert len(page_one["events"]) == 1
            assert page_one["events"][0]["start_at"].startswith("2025")
            assert page_one["events"][0]["cover_thumbnail_url"] == "/api/v1/media/a1/thumbnail"

            page_two = (await client.get("/api/v1/events?limit=1&offset=1")).json()
            assert page_two["total"] == 2
            assert len(page_two["events"]) == 1
            assert page_two["events"][0]["title"] == "Lake Weekend"
            assert page_two["events"][0]["cover_thumbnail_url"] == "/api/v1/media/b1/thumbnail"

            by_year = (await client.get("/api/v1/events?year=2024")).json()
            assert by_year["total"] == 1
            assert by_year["events"][0]["title"] == "Lake Weekend"

            by_title = (await client.get("/api/v1/events?q=lake")).json()
            assert by_title["total"] == 1
            assert by_title["events"][0]["title"] == "Lake Weekend"

            by_generated_title = (await client.get("/api/v1/events?q=may")).json()
            assert by_generated_title["total"] == 1
            assert by_generated_title["events"][0]["start_at"].startswith("2025")

            no_match = (await client.get("/api/v1/events?year=2024&q=lake&offset=1")).json()
            assert no_match["total"] == 1
            assert no_match["events"] == []

            # Refresh and rename responses also include cover_thumbnail_url.
            refreshed_api = (await client.post("/api/v1/events/refresh")).json()
            lake_refreshed = next(
                e for e in refreshed_api["events"] if e["title"] == "Lake Weekend"
            )
            assert lake_refreshed["cover_thumbnail_url"] == "/api/v1/media/b1/thumbnail"
            renamed_api = (
                await client.patch(
                    f"/api/v1/events/{lake.id}", json={"title": "Lake Escape"}
                )
            ).json()
            assert renamed_api["cover_thumbnail_url"] == "/api/v1/media/b1/thumbnail"

            # Soft-deleting the cover item clears cover_thumbnail_url via LEFT JOIN guard.
            a1 = ctx.media_repo.get_by_uid("a1")
            assert a1 is not None
            ctx.media_repo.soft_delete("a1")
            after_delete = (await client.get("/api/v1/events?year=2025")).json()
            assert after_delete["events"][0]["cover_thumbnail_url"] is None
            assert (await client.get("/api/v1/events?limit=0")).status_code == 422

            # Unicode filename streams cleanly with RFC 5987 Content-Disposition header.
            unicode_photo = photos / "café_2025.jpg"
            Image.new("RGB", (32, 32), color=(10, 20, 30)).save(unicode_photo, format="JPEG")
            await client.post("/api/v1/sync/run?full=true")
            media_items = (await client.get("/api/v1/media?limit=50")).json()["items"]
            unicode_item = next(m for m in media_items if m["filename"] == "café_2025.jpg")
            unicode_resp = await client.get(f"/api/v1/media/{unicode_item['uid']}/original")
            assert unicode_resp.status_code == 200
            assert "filename*=UTF-8''" in unicode_resp.headers["content-disposition"]
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_sync_run_returns_401_detail_for_unauthenticated_sidecar(tmp_path: Path) -> None:
    from proton_photo_hub.sources.proton_sidecar import SidecarRequestError

    class _UnauthProtonSource:
        source_key = "proton"

        def get_auth_status(self) -> dict[str, object]:
            return {"authenticated": False, "account_email": None, "mode": "keyring"}

        def start_login(self) -> dict[str, object]:
            raise SidecarRequestError(
                502, "Proton browser sign-in fork failed (HTTP 400): bad request", code="proton_upstream_error"
            )

        def sync_timeline(self, cursor: str | None, limit: int):
            raise SidecarRequestError(
                401,
                "Proton Drive session is not signed in. Click 'Sign in with Proton' in Settings first.",
                code="proton_auth_required",
            )

        def fetch_thumbnail(self, uid: str):  # pragma: no cover
            return None

        def open_original(self, uid: str):
            raise SidecarRequestError(
                502, "Proton Drive unreachable", code="proton_upstream_error"
            )

    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="proton",
        connector_url="http://127.0.0.1:8788",
        connector_secret="secret",
        ml_backend="stub",
    )
    ctx = HubContext.from_settings(settings, source=_UnauthProtonSource())
    ctx.media_repo.upsert(
        uid="p-1",
        media_type="photo",
        filename="p1.jpg",
        captured_at="2026-01-01T00:00:00+00:00",
    )
    app = create_app(ctx, start_scheduler=False)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 51010)),
            base_url="http://127.0.0.1:8787",
        ) as client:
            sync_res = await client.post("/api/v1/sync/run")
            assert sync_res.status_code == 401
            assert "Sign in with Proton" in sync_res.json()["detail"]

            login_res = await client.post("/api/v1/auth/login")
            assert login_res.status_code == 502
            assert "bad request" in login_res.json()["detail"]

            orig_res = await client.get("/api/v1/media/p-1/original")
            assert orig_res.status_code == 502
            assert "Proton Drive unreachable" in orig_res.json()["detail"]
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_missing_cluster_merge_returns_404_and_spa_sets_no_cache_on_index(
    tmp_path: Path,
) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    web_dist = tmp_path / "dist"
    assets_dir = web_dist / "assets"
    assets_dir.mkdir(parents=True)
    (web_dist / "index.html").write_text("<html><body>hub</body></html>", encoding="utf-8")
    (assets_dir / "index-hash.js").write_text("console.log('ok');", encoding="utf-8")

    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
    )
    ctx = HubContext.from_settings(settings)
    person = ctx.people_repo.create_person("Sarah")
    app = create_app(ctx, web_dist_dir=web_dist, start_scheduler=False)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 51020)),
            base_url="http://127.0.0.1:8787",
        ) as client:
            res = await client.post(
                "/api/v1/clusters/999999/merge-into-person",
                json={"person_id": person.id},
            )
            assert res.status_code == 404
            assert "Cluster not found" in res.json()["detail"]

            root_res = await client.get("/")
            assert root_res.status_code == 200
            assert root_res.headers.get("cache-control") == "no-cache"

            spa_res = await client.get("/people")
            assert spa_res.status_code == 200
            assert spa_res.headers.get("cache-control") == "no-cache"

            index_res = await client.get("/index.html")
            assert index_res.status_code == 200
            assert index_res.headers.get("cache-control") == "no-cache"

            asset_res = await client.get("/assets/index-hash.js")
            assert asset_res.status_code == 200
            assert asset_res.headers.get("cache-control") != "no-cache"
    finally:
        ctx.close()


@pytest.mark.asyncio
async def test_spa_static_asset_mime_types_and_cache_headers(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    web_dist = tmp_path / "dist"
    assets_dir = web_dist / "assets"
    assets_dir.mkdir(parents=True)
    (web_dist / "index.html").write_text("<html><body>hub</body></html>", encoding="utf-8")
    (web_dist / "sw.js").write_text(
        "self.addEventListener('fetch', () => {});", encoding="utf-8"
    )
    (web_dist / "manifest.webmanifest").write_text(
        '{"name": "Proton Photo Hub", "start_url": "/"}', encoding="utf-8"
    )
    (assets_dir / "app-abc123.js").write_text("console.log('ok');", encoding="utf-8")

    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
    )
    ctx = HubContext.from_settings(settings)
    app = create_app(ctx, web_dist_dir=web_dist, start_scheduler=False)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 51030)),
            base_url="http://127.0.0.1:8787",
        ) as client:
            index_res = await client.get("/")
            assert index_res.status_code == 200
            assert index_res.headers["content-type"].startswith("text/html")
            assert index_res.headers["cache-control"] == "no-cache"

            sw_res = await client.get("/sw.js")
            assert sw_res.status_code == 200
            assert sw_res.headers["content-type"].startswith("application/javascript")
            assert sw_res.headers["cache-control"] == "no-cache"

            manifest_res = await client.get("/manifest.webmanifest")
            assert manifest_res.status_code == 200
            assert manifest_res.headers["content-type"].startswith(
                "application/manifest+json"
            )
            assert manifest_res.headers["cache-control"] == "no-cache"

            asset_res = await client.get("/assets/app-abc123.js")
            assert asset_res.status_code == 200
            assert asset_res.headers["content-type"].split(";")[0] in {
                "application/javascript",
                "text/javascript",
            }
            assert (
                asset_res.headers["cache-control"]
                == "public, max-age=31536000, immutable"
            )
    finally:
        ctx.close()
