"""Local face detection & biometric embedding adapters (InsightFace buffalo_l + stub)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
from PIL import Image

from proton_photo_hub.config import HubSettings
from proton_photo_hub.ml.embeddings import l2_normalize


@dataclass(frozen=True)
class DetectedFace:
    bbox: tuple[float, float, float, float]  # normalized (x, y, w, h) in [0, 1]
    confidence: float
    embedding: np.ndarray


class FaceAnalyzer(Protocol):
    def detect_faces(self, image_path: Path) -> list[DetectedFace]: ...


class StubFaceAnalyzer:
    """Deterministic offline face detector for tests and stub mode."""

    def __init__(self, *, faces_by_name: dict[str, list[DetectedFace]] | None = None) -> None:
        self._faces_by_name = faces_by_name or {}

    def detect_faces(self, image_path: Path) -> list[DetectedFace]:
        with Image.open(image_path) as img:
            img.verify()
        matches = self._faces_by_name.get(image_path.name, [])
        return [
            DetectedFace(
                bbox=face.bbox,
                confidence=face.confidence,
                embedding=l2_normalize(face.embedding),
            )
            for face in matches
        ]


class InsightFaceAnalyzer:
    """Lazy-loading InsightFace ``buffalo_l`` (RetinaFace + ArcFace 512d) analyzer."""

    def __init__(self, *, model_name: str = "buffalo_l", det_size: tuple[int, int] = (640, 640)):
        self.model_name = model_name
        self.det_size = det_size
        self._app: object | None = None
        self._lock = threading.Lock()

    def _load(self) -> object:
        if self._app is not None:
            return self._app
        with self._lock:
            if self._app is not None:
                return self._app
            try:
                import onnxruntime as ort
                from insightface.app import FaceAnalysis
            except ImportError as exc:
                raise RuntimeError(
                    "Optional ML dependencies are not installed. "
                    "Run `uv sync --extra ml` inside services/hub/ or set HUB_ML_BACKEND=stub."
                ) from exc

            available = set(ort.get_available_providers())
            providers = (
                ["CUDAExecutionProvider", "CPUExecutionProvider"]
                if "CUDAExecutionProvider" in available
                else ["CPUExecutionProvider"]
            )
            app = FaceAnalysis(name=self.model_name, providers=providers)
            app.prepare(
                ctx_id=0 if "CUDAExecutionProvider" in providers else -1,
                det_size=self.det_size,
            )
            self._app = app
            return app

    def detect_faces(self, image_path: Path) -> list[DetectedFace]:
        app = self._load()
        with Image.open(image_path) as img:
            rgb = np.asarray(img.convert("RGB"))
        height, width = rgb.shape[:2]
        bgr = rgb[:, :, ::-1]
        raw_faces = app.get(bgr)  # type: ignore[attr-defined]
        results: list[DetectedFace] = []
        for face in raw_faces:
            x1, y1, x2, y2 = [float(v) for v in face.bbox]
            bx = max(0.0, min(1.0, x1 / width))
            by = max(0.0, min(1.0, y1 / height))
            bw = max(0.0, min(1.0 - bx, (x2 - x1) / width))
            bh = max(0.0, min(1.0 - by, (y2 - y1) / height))
            emb = l2_normalize(np.asarray(face.normed_embedding, dtype=np.float32))
            results.append(
                DetectedFace(bbox=(bx, by, bw, bh), confidence=float(face.det_score), embedding=emb)
            )
        return results


def create_face_analyzer(settings: HubSettings) -> FaceAnalyzer:
    if settings.ml_backend == "stub":
        return StubFaceAnalyzer()
    return InsightFaceAnalyzer()
