from pathlib import Path

import numpy as np
from PIL import Image

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import MediaRepository, PeopleRepository, VectorRepository
from proton_photo_hub.ml.clustering import FaceClusteringService
from proton_photo_hub.ml.embeddings import StubSemanticEmbedder
from proton_photo_hub.ml.faces import DetectedFace, StubFaceAnalyzer
from proton_photo_hub.ml.indexer import VisualIndexer


def _basis(dim: int, *weights: tuple[int, float]) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    for idx, val in weights:
        vec[idx] = val
    return vec / np.linalg.norm(vec)


def _save_webp(path: Path, color: tuple[int, int, int]) -> Path:
    Image.new("RGB", (100, 100), color=color).save(path, format="WEBP")
    return path


def test_indexer_processes_photos_and_video_thumbnails_isolates_corrupt_and_resumes(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    vec_repo = VectorRepository(db)
    people_repo = PeopleRepository(db)

    thumbs = tmp_path / "thumbs"
    thumbs.mkdir()
    crops = tmp_path / "crops"

    good1 = _save_webp(thumbs / "good1.webp", (10, 20, 30))
    good2 = _save_webp(thumbs / "good2.webp", (40, 50, 60))
    corrupt = thumbs / "corrupt.webp"
    corrupt.write_bytes(b"corrupted")
    video = _save_webp(thumbs / "video.webp", (0, 0, 0))

    m1 = media_repo.upsert(
        uid="m1", media_type="photo", filename="good1.webp", captured_at="2024-06-01T00:00:00+00:00",
        thumbnail_path=str(good1), thumbnail_variant="type2",
    )
    m_bad = media_repo.upsert(
        uid="m_bad", media_type="photo", filename="corrupt.webp", captured_at="2024-06-02T00:00:00+00:00",
        thumbnail_path=str(corrupt), thumbnail_variant="type2",
    )
    m_vid = media_repo.upsert(
        uid="m_vid", media_type="video", filename="video.webp", captured_at="2024-06-03T00:00:00+00:00",
        thumbnail_path=str(video), thumbnail_variant="type1",
    )

    face_vec = _basis(512, (0, 1.0))
    indexer = VisualIndexer(
        db=db,
        embedder=StubSemanticEmbedder(dim=768),
        face_analyzer=StubFaceAnalyzer(
            faces_by_name={
                "good1.webp": [DetectedFace((0.1, 0.1, 0.3, 0.3), 0.99, face_vec)]
            }
        ),
        clustering=FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3),
        face_crops_dir=crops,
        model_version="v1",
    )

    first_batch = indexer.index_pending_batch(limit=10)
    assert first_batch.indexed == 2
    assert first_batch.skipped == 0
    assert first_batch.failed == 1

    assert m1.id in vec_repo.get_media_embeddings([m1.id])
    dets = people_repo.list_detections_for_media(m1.id)
    assert len(dets) == 1
    assert dets[0].crop_path is not None
    assert Path(dets[0].crop_path).exists()
    assert media_repo.get_by_id(m_bad.id).indexed_status == "failed"
    assert media_repo.get_by_id(m_bad.id).indexed_error
    assert media_repo.get_by_id(m_vid.id).indexed_status == "indexed"
    assert m_vid.id in vec_repo.get_media_embeddings([m_vid.id])
    assert people_repo.list_detections_for_media(m_vid.id) == []

    # Second run skips already-indexed items and only picks up newly synced good2
    m2 = media_repo.upsert(
        uid="m2", media_type="photo", filename="good2.webp", captured_at="2024-06-04T00:00:00+00:00",
        thumbnail_path=str(good2), thumbnail_variant="type2",
    )
    second_batch = indexer.index_pending_batch(limit=10)
    assert second_batch.indexed == 1
    assert second_batch.skipped == 0
    assert second_batch.failed == 0
    assert media_repo.get_by_id(m2.id).indexed_status == "indexed"
    db.close()


def test_clustering_incremental_retroactive_and_override_safe(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)

    sarah_vec = _basis(512, (0, 1.0))
    leo_vec = _basis(512, (1, 1.0))
    other_vec = _basis(512, (2, 1.0))
    noise_vec = _basis(512, (3, 1.0))

    sarah = people_repo.create_person("Sarah", centroid=sarah_vec)
    leo = people_repo.create_person("Leo", centroid=leo_vec)

    def _media(uid: str) -> int:
        return media_repo.upsert(
            uid=uid, media_type="photo", filename=f"{uid}.jpg", captured_at="2024-06-01T00:00:00+00:00"
        ).id

    svc = FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3)

    # Confident match auto-assigns to Sarah
    d_sarah = people_repo.add_detection(
        media_id=_media("ms"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99,
        embedding=_basis(512, (0, 0.98), (4, 0.1)),
    )
    assert svc.assign_new_detection(d_sarah.id) == sarah.id
    assert people_repo.get_detection(d_sarah.id).manual_lock is False

    # Ambiguous midpoint between Sarah and Leo (margin < 0.05) stays unassigned
    d_ambig = people_repo.add_detection(
        media_id=_media("ma"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99,
        embedding=_basis(512, (0, 0.71), (1, 0.70)),
    )
    assert svc.assign_new_detection(d_ambig.id) is None

    # 3 similar unassigned faces form an unnamed cluster; 1 distinct singleton stays unclustered
    for i in range(3):
        people_repo.add_detection(
            media_id=_media(f"o{i}"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99,
            embedding=_basis(512, (2, 0.99), (10 + i, 0.05)),
        )
    d_noise = people_repo.add_detection(
        media_id=_media("noise"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99,
        embedding=noise_vec,
    )

    # Manually locked detection and ignored cluster must NOT move
    ignored_cluster = people_repo.create_cluster()
    people_repo.set_cluster_ignored(ignored_cluster.id, True)
    d_ignored = people_repo.add_detection(
        media_id=_media("ig"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99,
        embedding=_basis(512, (2, 0.99)), cluster_id=ignored_cluster.id, ignored=True,
    )
    d_locked = people_repo.add_detection(
        media_id=_media("lk"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99,
        embedding=other_vec, person_id=leo.id, manual_lock=True,
    )

    created = svc.cluster_unassigned()
    assert created >= 1
    unnamed = people_repo.list_unnamed_clusters()
    assert len(unnamed) == 1
    assert unnamed[0].detection_count == 3

    assert people_repo.get_detection(d_noise.id).cluster_id is None
    assert people_repo.get_detection(d_ignored.id).cluster_id == ignored_cluster.id
    assert people_repo.get_detection(d_ignored.id).ignored is True
    assert people_repo.get_detection(d_locked.id).person_id == leo.id
    assert people_repo.get_detection(d_locked.id).manual_lock is True

    # Retroactive matching pulls in an unclustered face matching a newly named Person
    maya_vec = _basis(512, (5, 1.0))
    maya = people_repo.create_person("Maya", centroid=maya_vec)
    d_maya_noise = people_repo.add_detection(
        media_id=_media("mn"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99,
        embedding=_basis(512, (5, 0.97), (6, 0.15)),
    )
    pulled = svc.retroactive_match_unassigned(maya.id)
    assert pulled == 1
    assert people_repo.get_detection(d_maya_noise.id).person_id == maya.id
    assert people_repo.get_detection(d_locked.id).person_id == leo.id
    assert people_repo.get_detection(d_ignored.id).person_id is None
    db.close()


def test_reindex_on_model_version_bump_preserves_manual_and_ignored_detections(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    thumbs = tmp_path / "thumbs"
    thumbs.mkdir()
    thumb = _save_webp(thumbs / "family.webp", (80, 90, 100))

    media = media_repo.upsert(
        uid="fam-1",
        media_type="photo",
        filename="family.webp",
        captured_at="2024-06-01T00:00:00+00:00",
        thumbnail_path=str(thumb),
        thumbnail_variant="type2",
    )
    leo_vec = _basis(512, (0, 1.0))
    stranger_vec = _basis(512, (1, 1.0))
    analyzer = StubFaceAnalyzer(
        faces_by_name={
            "family.webp": [
                DetectedFace((0.1, 0.1, 0.25, 0.25), 0.99, leo_vec),
                DetectedFace((0.6, 0.1, 0.25, 0.25), 0.95, stranger_vec),
            ]
        }
    )
    clustering = FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3)

    indexer_v1 = VisualIndexer(
        db=db,
        embedder=StubSemanticEmbedder(dim=768),
        face_analyzer=analyzer,
        clustering=clustering,
        face_crops_dir=tmp_path / "crops",
        model_version="v1",
    )
    indexer_v1.index_pending_batch(limit=10)
    dets = people_repo.list_detections_for_media(media.id)
    assert len(dets) == 2

    leo = people_repo.create_person("Leo", centroid=leo_vec)
    people_repo.assign_detection_to_person(dets[0].id, leo.id, manual_lock=True)
    ignored_cluster = people_repo.create_cluster()
    people_repo.assign_detection_to_cluster(dets[1].id, ignored_cluster.id)
    people_repo.set_cluster_ignored(ignored_cluster.id, True)

    # Bump model_version -> triggers re-index of fam-1
    indexer_v2 = VisualIndexer(
        db=db,
        embedder=StubSemanticEmbedder(dim=768),
        face_analyzer=analyzer,
        clustering=clustering,
        face_crops_dir=tmp_path / "crops",
        model_version="v2",
    )
    res = indexer_v2.index_pending_batch(limit=10)
    assert res.indexed == 1

    after = people_repo.list_detections_for_media(media.id)
    assert len(after) == 2
    assert after[0].id == dets[0].id
    assert after[0].person_id == leo.id
    assert after[0].manual_lock is True
    assert after[1].id == dets[1].id
    assert after[1].ignored is True
    assert after[1].cluster_id == ignored_cluster.id
    db.close()
