"""Full vertical end-to-end integration test using LocalFolderSource + stub ML."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

from proton_photo_hub.api.app import create_app
from proton_photo_hub.api.context import HubContext
from proton_photo_hub.config import HubSettings
from proton_photo_hub.ml.faces import DetectedFace


def _basis(dim: int, *weights: tuple[int, float]) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    for idx, val in weights:
        vec[idx] = val
    return vec / np.linalg.norm(vec)


def _write_exif_jpeg(path: Path, color: tuple[int, int, int], exif_dt: str) -> None:
    img = Image.new("RGB", (128, 128), color=color)
    exif = img.getexif()
    exif[36867] = exif_dt  # DateTimeOriginal
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    path.write_bytes(buf.getvalue())


class _E2EEmbedder:
    dim = 768

    def __init__(self, image_vecs: dict[str, np.ndarray], query_vecs: dict[str, np.ndarray]) -> None:
        self._image_vecs = image_vecs
        self._query_vecs = query_vecs
        self._call = 0

    def embed_image(self, image_path: Path) -> np.ndarray:
        self._call += 1
        return self._image_vecs.get(image_path.name, _basis(768, (10, 1.0)))

    def embed_query(self, text: str) -> np.ndarray:
        return self._query_vecs[text.strip().lower()]


class _E2EFaceAnalyzer:
    def __init__(self, face_map_by_uid: dict[str, list[DetectedFace]], thumb_to_uid: dict[str, str]) -> None:
        self._face_map = face_map_by_uid
        self._thumb_to_uid = thumb_to_uid

    def detect_faces(self, image_path: Path) -> list[DetectedFace]:
        uid = self._thumb_to_uid.get(str(image_path))
        if uid is None:
            return []
        return self._face_map.get(uid, [])


@pytest.mark.asyncio
async def test_e2e_local_full_lifecycle(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()

    # Day 1: 3 clear Leo photos + 1 noisy Leo photo (Event 1)
    _write_exif_jpeg(photos / "leo1.jpg", (20, 120, 220), "2024:06:01 10:00:00")
    _write_exif_jpeg(photos / "leo2.jpg", (30, 130, 220), "2024:06:01 11:00:00")
    _write_exif_jpeg(photos / "leo3.jpg", (40, 140, 220), "2024:06:01 12:00:00")
    _write_exif_jpeg(photos / "leo_noise.jpg", (50, 150, 220), "2024:06:01 13:00:00")
    # Day 3: 2 Uncle Bob photos (< min_cluster_size=3 -> unclustered)
    _write_exif_jpeg(photos / "bob1.jpg", (180, 90, 40), "2024:06:03 10:00:00")
    _write_exif_jpeg(photos / "bob2.jpg", (190, 95, 45), "2024:06:03 11:00:00")
    # Day 5: 3 Event 2 photos + 1 video (thumbnail-only)
    _write_exif_jpeg(photos / "lake1.jpg", (40, 180, 80), "2024:06:05 09:00:00")
    _write_exif_jpeg(photos / "lake2.jpg", (45, 185, 85), "2024:06:05 10:00:00")
    _write_exif_jpeg(photos / "lake3.jpg", (50, 190, 90), "2024:06:05 11:00:00")
    (photos / "clip.mp4").write_bytes(b"fake-video-content")

    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
        event_gap_hours=12.0,
        event_min_items=3,
        face_min_cluster_size=3,
    )
    ctx = HubContext.from_settings(settings)

    beach_vec = _basis(768, (0, 1.0))
    forest_vec = _basis(768, (1, 1.0))
    ctx.search_engine._embedder = _E2EEmbedder({}, {"beach": beach_vec})  # type: ignore[assignment]

    # Map deterministic filename -> uid once LocalFolderSource enumerates files
    timeline = ctx.source.sync_timeline(cursor=None, limit=50)
    uid_by_name = {item.filename: item.uid for item in timeline.items}

    leo_vec = _basis(512, (0, 1.0))
    leo_noisy_vec = _basis(512, (0, 0.85), (1, 0.526))  # cosine ~0.85 to Leo, >0.62
    bob_vec = _basis(512, (5, 1.0))
    bob_vec2 = _basis(512, (5, 0.98), (6, 0.15))

    from proton_photo_hub.sync.cache import safe_uid_relpath

    thumb_to_uid = {
        str(settings.thumbnails_dir / safe_uid_relpath(uid, suffix=".webp")): uid
        for uid in uid_by_name.values()
    }
    face_map = {
        uid_by_name["leo1.jpg"]: [DetectedFace((0.1, 0.1, 0.3, 0.3), 0.99, leo_vec)],
        uid_by_name["leo2.jpg"]: [DetectedFace((0.1, 0.1, 0.3, 0.3), 0.99, leo_vec)],
        uid_by_name["leo3.jpg"]: [DetectedFace((0.1, 0.1, 0.3, 0.3), 0.99, leo_vec)],
        uid_by_name["leo_noise.jpg"]: [DetectedFace((0.1, 0.1, 0.3, 0.3), 0.90, leo_noisy_vec)],
        uid_by_name["bob1.jpg"]: [DetectedFace((0.2, 0.2, 0.3, 0.3), 0.97, bob_vec)],
        uid_by_name["bob2.jpg"]: [DetectedFace((0.2, 0.2, 0.3, 0.3), 0.96, bob_vec2)],
    }
    ctx.indexer._face_analyzer = _E2EFaceAnalyzer(face_map, thumb_to_uid)  # type: ignore[assignment]

    # Return beach_vec for leo1.jpg thumbnail and forest_vec otherwise
    leo1_thumb = str(settings.thumbnails_dir / safe_uid_relpath(uid_by_name["leo1.jpg"], suffix=".webp"))

    class _ThumbAwareEmbedder:
        dim = 768

        def embed_image(self, image_path: Path) -> np.ndarray:
            return beach_vec if str(image_path) == leo1_thumb else forest_vec

        def embed_query(self, text: str) -> np.ndarray:
            return beach_vec

    ctx.indexer._embedder = _ThumbAwareEmbedder()  # type: ignore[assignment]
    ctx.search_engine._embedder = _ThumbAwareEmbedder()  # type: ignore[assignment]

    app = create_app(ctx, start_scheduler=False)
    try:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 53000)),
                base_url="http://127.0.0.1:8787",
            ) as local,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.99", 53001)),
                base_url="http://192.168.1.10:8787",
            ) as lan,
        ):
            # 1. Sync -> index -> events
            sync_res = (await local.post("/api/v1/sync/run")).json()
            assert sync_res["sync"]["synced_count"] == 10
            assert sync_res["index"]["indexed"] == 10
            assert sync_res["index"]["skipped"] == 0
            assert sync_res["events_count"] == 2

            # Video is thumbnail-only: indexed for semantic search, no faces detected
            clip_detail = (await local.get(f"/api/v1/media/{uid_by_name['clip.mp4']}")).json()
            assert clip_detail["indexed_status"] == "indexed"
            assert clip_detail["faces"] == []

            # 2. Largest unnamed cluster & crop preview
            people = (await local.get("/api/v1/people")).json()
            assert len(people["unnamed_clusters"]) == 1
            leo_cluster = people["unnamed_clusters"][0]
            assert leo_cluster["detection_count"] >= 3
            crop_res = await local.get(leo_cluster["sample_crop_urls"][0])
            assert crop_res.status_code == 200
            assert crop_res.headers["content-type"] == "image/webp"

            # 3. Name cluster "Leo" -> retroactively pulls in leo_noise
            leo = (
                await local.post(f"/api/v1/clusters/{leo_cluster['id']}/name", json={"name": "Leo"})
            ).json()
            assert leo["media_count"] == 4

            # 4. Direct lightbox tagging of unclustered Uncle Bob -> pulls in bob2
            bob1_detail = (await local.get(f"/api/v1/media/{uid_by_name['bob1.jpg']}")).json()
            bob1_face_id = bob1_detail["faces"][0]["id"]
            bob = (
                await local.post(
                    f"/api/v1/faces/{bob1_face_id}/tag",
                    json={"person_name": "Uncle Bob"},
                )
            ).json()
            assert bob["media_count"] == 2

            # 5. Hybrid Smart Search ("Leo 2024 beach") puts leo1.jpg first
            search_res = (await local.get("/api/v1/search?q=Leo 2024 beach")).json()
            assert search_res["parsed"]["person_names"] == ["Leo"]
            assert search_res["results"][0]["filename"] == "leo1.jpg"
            assert len(search_res["results"]) == 4

            # 6. Smart Collection "Leo" dynamically reflects a newly synced Leo photo
            smart_col = (
                await local.post(
                    "/api/v1/collections",
                    json={"name": "Leo All", "kind": "smart", "smart_query": "Leo"},
                )
            ).json()
            assert len((await local.get(f"/api/v1/collections/{smart_col['id']}/items")).json()["items"]) == 4

            # 7. Rename Event "Lake Weekend" -> survives refresh after adding lake4.jpg
            events = (await local.get("/api/v1/events")).json()["events"]
            lake_event = min(events, key=lambda e: e["item_count"])
            await local.patch(f"/api/v1/events/{lake_event['id']}", json={"title": "Lake Weekend"})
            _write_exif_jpeg(photos / "lake4.jpg", (55, 195, 95), "2024:06:05 12:00:00")
            await local.post("/api/v1/sync/run")
            refreshed_events = (await local.get("/api/v1/events")).json()["events"]
            renamed = next(e for e in refreshed_events if e["custom_title"] == "Lake Weekend")
            assert renamed["item_count"] == 4

            # 8. LAN pairing security + spoof block + revocation
            assert (await lan.get("/api/v1/media")).status_code == 401
            assert (
                await lan.get("/api/v1/media", headers={"X-Forwarded-For": "127.0.0.1"})
            ).status_code == 401
            pin = (await local.post("/api/v1/pairing/pins")).json()["pin"]
            exch = (
                await lan.post(
                    "/api/v1/pairing/exchange",
                    json={"pin": pin, "device_name": "Living Room TV"},
                )
            ).json()
            auth = {"Authorization": f"Bearer {exch['token']}"}
            assert (await lan.get("/api/v1/media", headers=auth)).status_code == 200
            assert (
                await lan.post(
                    "/api/v1/pairing/exchange",
                    json={"pin": pin, "device_name": "Replay"},
                )
            ).status_code == 401
            await local.post(f"/api/v1/pairing/devices/{exch['device']['id']}/revoke")
            assert (await lan.get("/api/v1/media", headers=auth)).status_code == 401

            # 9. Stream original (populates LRU cache), delete remote file -> soft-delete & prune
            orig_res = await local.get(f"/api/v1/media/{uid_by_name['leo1.jpg']}/original")
            assert orig_res.status_code == 200
            assert (await local.get("/api/v1/cache/stats")).json()["item_count"] == 1
            leo1_record = ctx.media_repo.get_by_uid(uid_by_name["leo1.jpg"])
            assert leo1_record is not None
            leo1_thumb_path = Path(leo1_record.thumbnail_path or "")
            assert leo1_thumb_path.exists()

            (photos / "leo1.jpg").unlink()
            reconcile = (await local.post("/api/v1/sync/run")).json()
            assert reconcile["sync"]["deleted_count"] == 1
            assert not leo1_thumb_path.exists()
            assert (await local.get("/api/v1/cache/stats")).json()["item_count"] == 0
            after_search = (await local.get("/api/v1/search?q=Leo")).json()
            assert after_search["total"] == 3
            people_after = (await local.get("/api/v1/people")).json()["people"]
            assert any(p["name"] == "Leo" and p["media_count"] == 3 for p in people_after)
    finally:
        ctx.close()
