from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from proton_photo_hub.config import HubSettings
from proton_photo_hub.ml.faces import (
    DetectedFace,
    InsightFaceAnalyzer,
    StubFaceAnalyzer,
    create_face_analyzer,
)


def test_stub_face_analyzer_validates_images_and_returns_faces(tmp_path: Path) -> None:
    landscape = tmp_path / "landscape.webp"
    Image.new("RGB", (128, 96), color=(20, 120, 60)).save(landscape, format="WEBP")
    group = tmp_path / "group.webp"
    Image.new("RGB", (128, 96), color=(220, 180, 140)).save(group, format="WEBP")

    emb = np.zeros(512, dtype=np.float32)
    emb[3] = 1.0
    preset = [
        DetectedFace(bbox=(0.1, 0.2, 0.2, 0.3), confidence=0.98, embedding=emb),
        DetectedFace(bbox=(0.5, 0.2, 0.2, 0.3), confidence=0.95, embedding=emb),
    ]
    analyzer = StubFaceAnalyzer(faces_by_name={"group.webp": preset})

    assert analyzer.detect_faces(landscape) == []
    found = analyzer.detect_faces(group)
    assert len(found) == 2
    assert found[0].embedding.shape == (512,)
    assert np.linalg.norm(found[0].embedding) == pytest.approx(1.0, abs=1e-5)

    corrupt = tmp_path / "corrupt.webp"
    corrupt.write_bytes(b"broken")
    with pytest.raises((OSError, ValueError)):
        analyzer.detect_faces(corrupt)


def test_create_face_analyzer_selects_backend(tmp_path: Path) -> None:
    stub_settings = HubSettings(_env_file=None, data_dir=tmp_path, ml_backend="stub")
    assert isinstance(create_face_analyzer(stub_settings), StubFaceAnalyzer)

    real_settings = HubSettings(_env_file=None, data_dir=tmp_path, ml_backend="real")
    assert isinstance(create_face_analyzer(real_settings), InsightFaceAnalyzer)
