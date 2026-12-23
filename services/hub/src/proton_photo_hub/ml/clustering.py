"""Override-safe incremental face matching, retroactive pull-in, and HDBSCAN clustering."""

from __future__ import annotations

import threading

import numpy as np
from sklearn.cluster import HDBSCAN

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import PeopleRepository
from proton_photo_hub.ml.embeddings import l2_normalize


def _compute_prototypes(
    vectors: np.ndarray,
    manual_locks: list[bool],
    max_prototypes: int,
    diversity_threshold: float = 0.80,
) -> list[tuple[np.ndarray, int]]:
    """Deterministically derive up to ``max_prototypes`` diverse L2-normalized prototypes."""
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix.reshape(1, -1)
    n = matrix.shape[0]
    if n == 0:
        return []
    if len(manual_locks) != n:
        raise ValueError("manual_locks length must match vectors")
    normalized = np.stack([l2_normalize(row) for row in matrix], axis=0)
    norms = np.linalg.norm(normalized, axis=1)
    valid_mask = norms > 0.0
    if not np.any(valid_mask):
        return [(l2_normalize(matrix.mean(axis=0)), n)]

    valid_indices = np.flatnonzero(valid_mask)
    valid_vecs = normalized[valid_indices]
    valid_locks = [bool(manual_locks[int(idx)]) for idx in valid_indices]
    nv = valid_vecs.shape[0]
    overall_mean = l2_normalize(valid_vecs.mean(axis=0))
    if nv == 1 or max_prototypes <= 1:
        return [(overall_mean, nv)]

    max_k = min(max_prototypes, nv)
    seed_indices = [int(np.argmax(valid_vecs @ overall_mean))]
    while len(seed_indices) < max_k:
        seeds = valid_vecs[seed_indices]
        max_sims = np.max(valid_vecs @ seeds.T, axis=1)
        max_sims[seed_indices] = np.inf
        next_idx = int(np.argmin(max_sims))
        if next_idx in seed_indices or float(max_sims[next_idx]) >= diversity_threshold:
            break
        seed_indices.append(next_idx)
    seeds = valid_vecs[seed_indices].copy()

    labels = np.full(nv, -1, dtype=np.intp)
    for _ in range(10):
        scores = valid_vecs @ seeds.T
        new_labels = np.argmax(scores, axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for cluster_idx in range(seeds.shape[0]):
            members = valid_vecs[labels == cluster_idx]
            if members.shape[0] > 0:
                seeds[cluster_idx] = l2_normalize(members.mean(axis=0))

    retained: list[tuple[int, np.ndarray, int]] = []
    for cluster_idx in range(seeds.shape[0]):
        member_indices = np.flatnonzero(labels == cluster_idx)
        count = int(member_indices.size)
        if count == 0:
            continue
        has_lock = any(valid_locks[int(idx)] for idx in member_indices)
        if count >= 2 or has_lock:
            prototype = l2_normalize(valid_vecs[member_indices].mean(axis=0))
            retained.append((cluster_idx, prototype, count))
    if not retained:
        return [(overall_mean, nv)]
    retained.sort(key=lambda item: (-item[2], item[0]))
    return [(prototype, count) for _, prototype, count in retained]


class FaceClusteringService:
    """Assigns faces to named Persons incrementally and clusters unassigned faces."""

    def __init__(
        self,
        *,
        db: Database,
        threshold: float = 0.62,
        margin: float = 0.05,
        min_cluster_size: int = 3,
        max_prototypes: int = 5,
    ) -> None:
        self._db = db
        self.threshold = threshold
        self.margin = margin
        self.min_cluster_size = min_cluster_size
        self.max_prototypes = max_prototypes
        self._people_repo = PeopleRepository(db)
        self._lock = threading.RLock()

    def recompute_person_centroid(self, person_id: int) -> np.ndarray | None:
        """Recompute L2-normalized mean centroid/prototypes while retaining centroid if empty."""
        with self._lock:
            detections = self._people_repo.list_detections_for_person(person_id, active_only=True)
            person = self._people_repo.get_person(person_id)
            if person is None:
                return None
            if not detections:
                self._people_repo.replace_person_prototypes(person_id, [])
                return person.centroid
            stacked = np.stack([l2_normalize(det.embedding) for det in detections], axis=0)
            centroid = l2_normalize(stacked.mean(axis=0))
            active_ids = {det.id for det in detections}
            rep_id = (
                person.representative_detection_id
                if person.representative_detection_id in active_ids
                else detections[0].id
            )
            self._people_repo.update_person_centroid(
                person_id, centroid, representative_detection_id=rep_id
            )
            prototypes = _compute_prototypes(
                stacked,
                [det.manual_lock for det in detections],
                self.max_prototypes,
            )
            self._people_repo.replace_person_prototypes(person_id, prototypes)
            return centroid

    def _person_prototype_vectors(
        self,
        person_id: int,
        centroid: np.ndarray | None,
        all_prototypes: dict[int, list[np.ndarray]],
    ) -> list[np.ndarray]:
        prototypes = all_prototypes.get(person_id) or []
        if prototypes:
            return prototypes
        if centroid is not None:
            return [centroid]
        return []

    def match_embedding(self, embedding: np.ndarray) -> int | None:
        """Return matching ``person_id`` if top cosine score and margin clear thresholds."""
        query = l2_normalize(embedding)
        all_prototypes = self._people_repo.list_all_prototypes()
        scores: list[tuple[float, int]] = []
        for person in self._people_repo.list_people():
            prototypes = self._person_prototype_vectors(
                person.id, person.centroid, all_prototypes
            )
            if not prototypes:
                continue
            score = max(float(np.dot(query, l2_normalize(proto))) for proto in prototypes)
            scores.append((score, person.id))

        if not scores:
            return None
        scores.sort(key=lambda pair: pair[0], reverse=True)
        best_score, best_person_id = scores[0]
        if best_score < self.threshold:
            return None
        if len(scores) >= 2:
            second_score = scores[1][0]
            if (best_score - second_score) < self.margin:
                return None
        return best_person_id

    def assign_or_queue(self, detection_id: int) -> int | None:
        """Assign to an unambiguous matching Person, otherwise leave queued for clustering."""
        return self.assign_new_detection(detection_id)

    def assign_new_detection(self, detection_id: int) -> int | None:
        """Auto-assign a newly extracted detection when unambiguously above threshold."""
        with self._lock:
            det = self._people_repo.get_detection(detection_id)
            if det is None or det.manual_lock or det.ignored or det.person_id is not None:
                return det.person_id if det is not None else None
            matched_person_id = self.match_embedding(det.embedding)
            if matched_person_id is None:
                return None
            self._people_repo.assign_detections_to_people_batch(
                [(detection_id, matched_person_id)], manual_lock=False
            )
            self.recompute_person_centroid(matched_person_id)
            return matched_person_id

    def retroactive_match_unassigned(self, target_person_id: int | None = None) -> int:
        """Scan unassigned, non-locked, non-ignored detections and pull matching faces in."""
        with self._lock:
            all_prototypes = self._people_repo.list_all_prototypes()
            person_ids: list[int] = []
            prototype_rows: list[np.ndarray] = []
            offsets: list[int] = []
            for person in self._people_repo.list_people():
                prototypes = self._person_prototype_vectors(
                    person.id, person.centroid, all_prototypes
                )
                if not prototypes:
                    continue
                offsets.append(len(prototype_rows))
                person_ids.append(person.id)
                prototype_rows.extend(l2_normalize(proto) for proto in prototypes)
            if not person_ids:
                self._people_repo.retire_empty_unnamed_clusters()
                return 0
            unassigned = self._people_repo.list_unassigned_detections()
            if not unassigned:
                self._people_repo.retire_empty_unnamed_clusters()
                return 0

            prototype_matrix = np.stack(prototype_rows, axis=0)  # (M, D)
            det_matrix = np.stack([l2_normalize(det.embedding) for det in unassigned], axis=0)  # (N, D)
            raw_scores = det_matrix @ prototype_matrix.T  # (N, M)
            scores_matrix = np.maximum.reduceat(raw_scores, offsets, axis=1)  # (N, P)
            num_people = len(person_ids)

            if num_people == 1:
                best_indices = np.zeros(len(unassigned), dtype=np.intp)
                valid = scores_matrix[:, 0] >= self.threshold
            else:
                top2_idx = np.argpartition(scores_matrix, -2, axis=1)[:, -2:]
                row_idx = np.arange(len(unassigned))
                s0 = scores_matrix[row_idx, top2_idx[:, 0]]
                s1 = scores_matrix[row_idx, top2_idx[:, 1]]
                swap = s1 > s0
                best_indices = np.where(swap, top2_idx[:, 1], top2_idx[:, 0])
                best_scores = np.where(swap, s1, s0)
                second_scores = np.where(swap, s0, s1)
                valid = (best_scores >= self.threshold) & (
                    (best_scores - second_scores) >= self.margin
                )

            assignments: list[tuple[int, int]] = []
            touched_people: set[int] = set()
            for idx in np.flatnonzero(valid):
                matched_id = person_ids[int(best_indices[idx])]
                if target_person_id is not None and matched_id != target_person_id:
                    continue
                assignments.append((unassigned[int(idx)].id, matched_id))
                touched_people.add(matched_id)

            self._people_repo.assign_detections_to_people_batch(assignments, manual_lock=False)
            for person_id in touched_people:
                self.recompute_person_centroid(person_id)
            self._people_repo.retire_empty_unnamed_clusters()
            return len(assignments)

    def rebuild_all_prototypes_and_rematch(self) -> dict[str, int]:
        """Recompute centroids/prototypes for all named Persons and re-match unassigned faces."""
        with self._lock:
            people_updated = 0
            for person in self._people_repo.list_people():
                has_active = bool(
                    self._people_repo.list_detections_for_person(person.id, active_only=True)
                )
                recomputed = self.recompute_person_centroid(person.id)
                if has_active and recomputed is not None:
                    people_updated += 1
            matched_faces = self.retroactive_match_unassigned(target_person_id=None)
            new_clusters = self.cluster_unassigned()
            remaining_unassigned = self._people_repo.count_unassigned_detections()
            return {
                "people_updated": people_updated,
                "matched_faces": matched_faces,
                "new_clusters": new_clusters,
                "remaining_unassigned": remaining_unassigned,
            }

    def cluster_unassigned(self) -> int:
        """Run HDBSCAN on unclustered, unassigned, non-locked, non-ignored detections."""
        with self._lock:
            candidates = [
                det
                for det in self._people_repo.list_unassigned_detections()
                if det.cluster_id is None
            ]
            if len(candidates) < max(2, self.min_cluster_size):
                return 0

            matrix = np.stack([l2_normalize(det.embedding) for det in candidates], axis=0)
            clusterer = HDBSCAN(
                min_cluster_size=self.min_cluster_size,
                metric="euclidean",
                allow_single_cluster=True,
            )
            labels = clusterer.fit_predict(matrix)

            grouped: dict[int, list[int]] = {}
            for idx, (det, raw_label) in enumerate(zip(candidates, labels, strict=True)):
                label = int(raw_label)
                if label < 0:
                    continue
                grouped.setdefault(label, []).append(idx)

            created_clusters = 0
            for indices in grouped.values():
                cluster_vecs = matrix[indices]
                centroid = l2_normalize(cluster_vecs.mean(axis=0))
                coherent_ids = [
                    candidates[i].id
                    for i in indices
                    if float(np.dot(matrix[i], centroid)) >= self.threshold
                ]
                if len(coherent_ids) < self.min_cluster_size:
                    continue
                cluster = self._people_repo.create_cluster(representative_detection_id=coherent_ids[0])
                self._people_repo.assign_detections_to_cluster_batch(coherent_ids, cluster.id)
                created_clusters += 1
            return created_clusters
