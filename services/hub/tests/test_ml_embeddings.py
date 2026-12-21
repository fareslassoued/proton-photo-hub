from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from proton_photo_hub.config import HubSettings
from proton_photo_hub.ml.embeddings import (
    EmbeddingGemma2Embedder,
    StubSemanticEmbedder,
    create_semantic_embedder,
    detect_safe_torch_device,
    format_query_prompt,
)


def test_format_query_prompt_uses_embeddinggemma_prefix() -> None:
    assert format_query_prompt("beach sunset") == "task: search result | query: beach sunset"


def test_stub_semantic_embedder_returns_normalized_deterministic_vectors(tmp_path: Path) -> None:
    img_path = tmp_path / "photo.webp"
    Image.new("RGB", (64, 64), color=(10, 140, 220)).save(img_path, format="WEBP")

    embedder = StubSemanticEmbedder(dim=768)
    v1 = embedder.embed_image(img_path)
    v2 = embedder.embed_image(img_path)
    q1 = embedder.embed_query("beach sunset")
    q2 = embedder.embed_query("beach sunset")

    assert v1.shape == (768,)
    assert v1.dtype == np.float32
    assert np.linalg.norm(v1) == pytest.approx(1.0, abs=1e-5)
    assert np.allclose(v1, v2)

    assert q1.shape == (768,)
    assert np.linalg.norm(q1) == pytest.approx(1.0, abs=1e-5)
    assert np.allclose(q1, q2)

    corrupt = tmp_path / "corrupt.webp"
    corrupt.write_bytes(b"not-an-image")
    with pytest.raises((OSError, ValueError)):
        embedder.embed_image(corrupt)


def test_create_semantic_embedder_selects_backend(tmp_path: Path) -> None:
    stub_settings = HubSettings(_env_file=None, data_dir=tmp_path, ml_backend="stub")
    assert isinstance(create_semantic_embedder(stub_settings), StubSemanticEmbedder)

    real_settings = HubSettings(_env_file=None, data_dir=tmp_path, ml_backend="real")
    real_embedder = create_semantic_embedder(real_settings)
    assert isinstance(real_embedder, EmbeddingGemma2Embedder)


def test_detect_safe_torch_device_handles_sigsegv_and_cuda_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    import subprocess

    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.setattr(
        "proton_photo_hub.ml.embeddings.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], returncode=-11),
    )
    assert detect_safe_torch_device("auto", force_probe=True) == "cpu"
    assert os.environ.get("CUDA_VISIBLE_DEVICES") == ""

    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    preloaded_calls = 0

    def _fake_preload() -> list[str]:
        nonlocal preloaded_calls
        preloaded_calls += 1
        return ["/usr/lib/wsl/lib/libcuda.so.1"]

    monkeypatch.setattr("proton_photo_hub.ml.embeddings._preload_wsl_cuda_libs", _fake_preload)
    monkeypatch.setattr(
        "proton_photo_hub.ml.embeddings.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], returncode=0),
    )
    assert detect_safe_torch_device("auto", force_probe=True) == "cuda"
    assert preloaded_calls == 1
