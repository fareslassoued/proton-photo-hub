"""Person & Face Cluster curation with face crops, onboarding, and retroactive pull-in."""

from __future__ import annotations

from pathlib import Path

from proton_photo_hub.db import Database
from proton_photo_hub.db.models import FaceClusterRecord, PersonRecord
from proton_photo_hub.db.repositories import MediaRepository, PeopleRepository
from proton_photo_hub.ml.clustering import FaceClusteringService
from proton_photo_hub.ml.crops import generate_face_crop


class PeopleService:
    """High-level curation operations preserving manual edits across sync/clustering."""

    def __init__(
        self,
        *,
        db: Database,
        clustering: FaceClusteringService,
        face_crops_dir: Path,
    ) -> None:
        self._db = db
        self._clustering = clustering
        self.face_crops_dir = face_crops_dir
        self._people_repo = PeopleRepository(db)
        self._media_repo = MediaRepository(db)
        self.face_crops_dir.mkdir(parents=True, exist_ok=True)

    def list_people(self) -> list[PersonRecord]:
        return self._people_repo.list_people()

    def rematch_unassigned_faces(self) -> dict[str, int]:
        """Rebuild multi-prototypes for all named Persons and pull in eligible unassigned faces."""
        return self._clustering.rebuild_all_prototypes_and_rematch()

    def list_unnamed_clusters(
        self, *, include_ignored: bool = False, sample_limit: int = 4
    ) -> list[dict[str, object]]:
        clusters = self._people_repo.list_unnamed_clusters(include_ignored=include_ignored)
        result: list[dict[str, object]] = []
        for cluster in clusters:
            detections = self._people_repo.list_detections_for_cluster(
                cluster.id, unassigned_only=not include_ignored
            )
            if include_ignored:
                detections = [det for det in detections if det.person_id is None]
            sample_ids = [det.id for det in detections[:sample_limit]]
            active_ids = {det.id for det in detections}
            representative = cluster.representative_detection_id
            if representative not in active_ids:
                representative = sample_ids[0] if sample_ids else None
            result.append(
                {
                    "id": cluster.id,
                    "detection_count": cluster.detection_count,
                    "representative_detection_id": representative,
                    "sample_detection_ids": sample_ids,
                    "ignored": cluster.ignored,
                }
            )
        return result

    def get_or_create_crop(self, detection_id: int) -> Path | None:
        det = self._people_repo.get_detection(detection_id)
        if det is None:
            return None
        if det.crop_path and Path(det.crop_path).exists():
            return Path(det.crop_path)
        media = self._media_repo.get_by_id(det.media_id)
        if media is None or not media.thumbnail_path:
            return None
        thumb = Path(media.thumbnail_path)
        if not thumb.exists():
            return None
        out = self.face_crops_dir / f"{det.id}.webp"
        generate_face_crop(thumb, det.bbox, out)
        self._people_repo.set_detection_crop_path(det.id, str(out))
        return out

    def _get_or_create_person(self, name: str) -> PersonRecord:
        existing = self._people_repo.get_person_by_name(name)
        if existing is not None:
            return existing
        return self._people_repo.create_person(name)

    def _curatable_cluster_detection_ids(self, cluster_id: int) -> list[int]:
        """Detections a cluster-wide name/merge may move.

        For unnamed clusters only faces still awaiting a Person are moved, so faces that
        were cherry-picked, reassigned, or auto-matched elsewhere are never overwritten.
        """
        cluster = self._people_repo.get_cluster(cluster_id)
        if cluster is None or cluster.person_id is None:
            return [
                det.id
                for det in self._people_repo.list_detections_for_cluster(
                    cluster_id, unassigned_only=True
                )
            ]
        return [
            det.id
            for det in self._people_repo.list_detections_for_cluster(cluster_id)
            if det.person_id == cluster.person_id and not det.ignored
        ]

    def name_cluster(self, cluster_id: int, name: str) -> PersonRecord:
        detection_ids = self._curatable_cluster_detection_ids(cluster_id)
        person = self._get_or_create_person(name)
        self._people_repo.assign_detections_to_person_batch(
            detection_ids,
            person.id,
            manual_lock=True,
            cluster_id=cluster_id,
        )
        self._people_repo.set_cluster_person(cluster_id, person.id, retired=False)
        self._clustering.recompute_person_centroid(person.id)
        self._clustering.retroactive_match_unassigned(target_person_id=person.id)
        updated = self._people_repo.get_person(person.id)
        assert updated is not None
        return updated

    def merge_cluster_into_person(self, cluster_id: int, target_person_id: int) -> PersonRecord:
        cluster = self._people_repo.get_cluster(cluster_id)
        if cluster is None:
            raise ValueError(f"Cluster not found: {cluster_id}")
        person = self._people_repo.get_person(target_person_id)
        if person is None:
            raise ValueError(f"Person not found: {target_person_id}")
        detection_ids = self._curatable_cluster_detection_ids(cluster_id)
        self._people_repo.assign_detections_to_person_batch(
            detection_ids,
            target_person_id,
            manual_lock=True,
            cluster_id=cluster_id,
        )
        self._people_repo.set_cluster_person(cluster_id, target_person_id, retired=True)
        self._clustering.recompute_person_centroid(target_person_id)
        self._clustering.retroactive_match_unassigned(target_person_id=target_person_id)
        updated = self._people_repo.get_person(target_person_id)
        assert updated is not None
        return updated

    def merge_people(self, source_person_id: int, target_person_id: int) -> PersonRecord:
        if source_person_id == target_person_id:
            person = self._people_repo.get_person(target_person_id)
            if person is None:
                raise ValueError(f"Person not found: {target_person_id}")
            return person
        source = self._people_repo.get_person(source_person_id)
        target = self._people_repo.get_person(target_person_id)
        if target is None:
            raise ValueError(f"Person not found: {target_person_id}")
        source_name = source.name if source is not None else None
        source_dets = self._people_repo.list_detections_for_person(
            source_person_id, active_only=False
        )
        self._people_repo.assign_detections_to_person_batch(
            [det.id for det in source_dets],
            target_person_id,
            manual_lock=True,
        )
        # Re-parent and retire source clusters + aliases BEFORE deleting source person so
        # ON DELETE SET NULL/CASCADE cannot resurrect clusters or drop aliases.
        self._people_repo.retire_clusters_for_person(source_person_id, target_person_id)
        self._people_repo.transfer_aliases(source_person_id, target_person_id)
        self._people_repo.delete_person(source_person_id)
        if source_name and source_name.strip().lower() != target.normalized_name:
            try:
                self._people_repo.add_person_alias(target_person_id, source_name)
            except ValueError:
                pass
        self._clustering.recompute_person_centroid(target_person_id)
        self._clustering.retroactive_match_unassigned(target_person_id=target_person_id)
        updated = self._people_repo.get_person(target_person_id)
        assert updated is not None
        return updated

    def add_alias(self, person_id: int, alias: str) -> PersonRecord:
        self._people_repo.add_person_alias(person_id, alias)
        updated = self._people_repo.get_person(person_id)
        assert updated is not None
        return updated

    def remove_alias(self, person_id: int, alias_id: int) -> PersonRecord:
        person = self._people_repo.get_person(person_id)
        if person is None:
            raise ValueError(f"Person not found: {person_id}")
        deleted = self._people_repo.delete_person_alias(person_id, alias_id)
        if not deleted:
            raise ValueError(f"Alias not found: {alias_id}")
        updated = self._people_repo.get_person(person_id)
        assert updated is not None
        return updated

    def list_cluster_faces(
        self, cluster_id: int, *, limit: int = 120, offset: int = 0
    ) -> dict[str, object]:
        cluster = self._people_repo.get_cluster(cluster_id)
        if cluster is None:
            raise ValueError(f"Cluster not found: {cluster_id}")
        rows, total = self._people_repo.list_cluster_faces(
            cluster_id, person_id=cluster.person_id, limit=limit, offset=offset
        )
        faces: list[dict[str, object]] = []
        for row in rows:
            bbox = row["bbox"]
            assert isinstance(bbox, tuple)
            face_id = int(row["id"])  # type: ignore[arg-type]
            media_uid = str(row["media_uid"])
            faces.append(
                {
                    "id": face_id,
                    "media_id": int(row["media_id"]),  # type: ignore[arg-type]
                    "media_uid": media_uid,
                    "filename": str(row["filename"]),
                    "captured_at": str(row["captured_at"]),
                    "bbox": {
                        "x": float(bbox[0]),
                        "y": float(bbox[1]),
                        "w": float(bbox[2]),
                        "h": float(bbox[3]),
                    },
                    "confidence": float(row["confidence"]),  # type: ignore[arg-type]
                    "crop_url": f"/api/v1/faces/{face_id}/crop",
                    "thumbnail_url": f"/api/v1/media/{media_uid}/thumbnail",
                }
            )
        return {
            "cluster_id": cluster_id,
            "total": total,
            "limit": limit,
            "offset": offset,
            "faces": faces,
        }

    def assign_detections(
        self,
        detection_ids: list[int],
        *,
        person_id: int | None = None,
        person_name: str | None = None,
    ) -> PersonRecord:
        unique_ids = list(dict.fromkeys(int(det_id) for det_id in detection_ids))
        if not unique_ids:
            raise ValueError("Must provide at least one detection ID to assign")
        cleaned_name = person_name.strip() if person_name else ""
        if person_id is None and not cleaned_name:
            raise ValueError("Provide either person_id or person_name")
        if person_id is not None:
            target = self._people_repo.get_person(person_id)
            if target is None:
                raise ValueError(f"Person not found: {person_id}")
        else:
            target = self._get_or_create_person(cleaned_name)

        previous_people: set[int] = set()
        for det_id in unique_ids:
            det = self._people_repo.get_detection(det_id)
            if det is not None and det.person_id is not None and det.person_id != target.id:
                previous_people.add(det.person_id)

        self._people_repo.assign_detections_to_person_batch(
            unique_ids, target.id, manual_lock=True, clear_cluster=True
        )
        for touched_person_id in sorted(previous_people | {target.id}):
            self._clustering.recompute_person_centroid(touched_person_id)
        self._people_repo.retire_empty_unnamed_clusters()
        self._clustering.retroactive_match_unassigned(target_person_id=target.id)
        updated = self._people_repo.get_person(target.id)
        assert updated is not None
        return updated

    def ignore_detections(self, detection_ids: list[int]) -> int:
        unique_ids = list(dict.fromkeys(int(det_id) for det_id in detection_ids))
        if not unique_ids:
            raise ValueError("Must provide at least one detection ID to ignore")
        affected_people: set[int] = set()
        for det_id in unique_ids:
            det = self._people_repo.get_detection(det_id)
            if det is not None and det.person_id is not None:
                affected_people.add(det.person_id)
        ignored_count = self._people_repo.ignore_detections(unique_ids)
        for person_id in sorted(affected_people):
            self._clustering.recompute_person_centroid(person_id)
        self._people_repo.retire_empty_unnamed_clusters()
        return ignored_count

    def split_detections(self, detection_ids: list[int]) -> FaceClusterRecord:
        if not detection_ids:
            raise ValueError("Must provide at least one detection ID to split")
        cluster = self._people_repo.create_cluster(representative_detection_id=detection_ids[0])
        touched_people: set[int] = set()
        for det_id in detection_ids:
            det = self._people_repo.get_detection(det_id)
            if det is None:
                continue
            if det.person_id is not None:
                touched_people.add(det.person_id)
            self._people_repo.assign_detection_to_cluster(
                det_id, cluster.id, clear_person=True, manual_lock=True
            )
        for pid in touched_people:
            self._clustering.recompute_person_centroid(pid)
        refreshed = self._people_repo.get_cluster(cluster.id)
        assert refreshed is not None
        return refreshed

    def reassign_detection(self, detection_id: int, target_person_id: int) -> PersonRecord:
        det = self._people_repo.get_detection(detection_id)
        if det is None:
            raise ValueError(f"Face detection not found: {detection_id}")
        target = self._people_repo.get_person(target_person_id)
        if target is None:
            raise ValueError(f"Person not found: {target_person_id}")
        previous_person_id = det.person_id
        self._people_repo.assign_detection_to_person(
            detection_id, target_person_id, manual_lock=True, clear_cluster=True
        )
        if previous_person_id is not None and previous_person_id != target_person_id:
            self._clustering.recompute_person_centroid(previous_person_id)
        self._clustering.recompute_person_centroid(target_person_id)
        self._people_repo.retire_empty_unnamed_clusters()
        self._clustering.retroactive_match_unassigned(target_person_id=target_person_id)
        updated = self._people_repo.get_person(target_person_id)
        assert updated is not None
        return updated

    def tag_detection(
        self,
        detection_id: int,
        *,
        person_id: int | None = None,
        person_name: str | None = None,
    ) -> PersonRecord:
        """Directly tag an unclustered or existing face detection as a locked Person."""
        det = self._people_repo.get_detection(detection_id)
        if det is None:
            raise ValueError(f"Face detection not found: {detection_id}")
        if person_id is None and not (person_name and person_name.strip()):
            raise ValueError("Provide either person_id or person_name")
        if person_id is not None:
            return self.reassign_detection(detection_id, person_id)
        assert person_name is not None
        person = self._get_or_create_person(person_name)
        return self.reassign_detection(detection_id, person.id)

    def ignore_cluster(self, cluster_id: int, ignored: bool = True) -> None:
        self._people_repo.set_cluster_ignored(cluster_id, ignored)
