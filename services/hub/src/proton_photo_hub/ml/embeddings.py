"""Semantic multimodal embedding adapters (EmbeddingGemma 2 440M + stub)."""

from __future__ import annotations

import ctypes
import glob
import hashlib
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
from PIL import Image

from proton_photo_hub.config import HubSettings

logger = logging.getLogger(__name__)

DEFAULT_MODEL_ID = "google/embeddinggemma-2"

_WSL_CUDA_LIB_PATTERNS = (
    "/usr/lib/wsl/lib/libcuda.so.1",
    "/usr/lib/wsl/drivers/*/libnvidia-ptxjitcompiler.so.1",
)

_CACHED_SAFE_DEVICE: str | None = None
_PROBE_LOCK = threading.Lock()


def _preload_wsl_cuda_libs() -> list[str]:
    """Preload WSL2 NVIDIA driver libraries so stale Linux libs do not shadow them."""
    loaded: list[str] = []
    for pattern in _WSL_CUDA_LIB_PATTERNS:
        for lib_path in sorted(glob.glob(pattern)):
            try:
                ctypes.CDLL(lib_path, mode=ctypes.RTLD_GLOBAL)
                loaded.append(lib_path)
            except OSError:
                pass
    return loaded


def detect_safe_torch_device(
    preferred: Literal["auto", "cpu", "cuda"] = "auto",
    *,
    force_probe: bool = False,
) -> str:
    """Safely pick ``cuda`` or ``cpu`` without crashing the host process on CUDA SIGSEGV."""
    global _CACHED_SAFE_DEVICE
    if preferred == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        return "cpu"
    if preferred == "cuda":
        _preload_wsl_cuda_libs()
        return "cuda"

    with _PROBE_LOCK:
        if not force_probe and _CACHED_SAFE_DEVICE is not None:
            return _CACHED_SAFE_DEVICE
        if os.environ.get("CUDA_VISIBLE_DEVICES") == "":
            _CACHED_SAFE_DEVICE = "cpu"
            return "cpu"

        probe_code = (
            "import ctypes, glob, sys\n"
            "for pat in ('/usr/lib/wsl/lib/libcuda.so.1', "
            "'/usr/lib/wsl/drivers/*/libnvidia-ptxjitcompiler.so.1'):\n"
            "    for p in sorted(glob.glob(pat)):\n"
            "        try:\n"
            "            ctypes.CDLL(p, mode=ctypes.RTLD_GLOBAL)\n"
            "        except OSError:\n"
            "            pass\n"
            "import torch\n"
            "sys.exit(0 if torch.cuda.is_available() else 1)\n"
        )
        try:
            proc = subprocess.run(
                [sys.executable, "-c", probe_code],
                capture_output=True,
                timeout=15,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            logger.warning("CUDA availability probe failed (%s); falling back to CPU.", exc)
            os.environ["CUDA_VISIBLE_DEVICES"] = ""
            _CACHED_SAFE_DEVICE = "cpu"
            return "cpu"

        if proc.returncode == 0:
            _preload_wsl_cuda_libs()
            logger.info("CUDA GPU enabled for local ML indexing.")
            _CACHED_SAFE_DEVICE = "cuda"
            return "cuda"

        logger.warning(
            "CUDA availability probe exited with code %s; disabling CUDA and using CPU.",
            proc.returncode,
        )
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        _CACHED_SAFE_DEVICE = "cpu"
        return "cpu"


def l2_normalize(vector: np.ndarray) -> np.ndarray:
    arr = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm == 0.0:
        return arr
    return arr / norm


def format_query_prompt(query: str) -> str:
    """Format search queries using EmbeddingGemma 2's required task prefix."""
    return f"task: search result | query: {query.strip()}"


def format_document_prompt(text: str) -> str:
    """Format extracted OCR/document text using EmbeddingGemma 2's document prefix."""
    return f"title: none | text: {text.strip()}"


class SemanticEmbedder(Protocol):
    dim: int

    def embed_image(self, image_path: Path) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class StubSemanticEmbedder:
    """Deterministic offline embedder for tests and local development without ML weights."""

    def __init__(self, *, dim: int = 768) -> None:
        self.dim = dim

    def _vector_from_bytes(self, payload: bytes) -> np.ndarray:
        digest = hashlib.sha256(payload).digest()
        seed = int.from_bytes(digest[:8], "big")
        rng = np.random.default_rng(seed)
        return l2_normalize(rng.standard_normal(self.dim).astype(np.float32))

    def embed_image(self, image_path: Path) -> np.ndarray:
        with Image.open(image_path) as img:
            img.verify()
        return self._vector_from_bytes(image_path.read_bytes())

    def embed_query(self, text: str) -> np.ndarray:
        prompt = format_query_prompt(text)
        return self._vector_from_bytes(prompt.encode("utf-8"))

    def embed_document(self, text: str) -> np.ndarray:
        prompt = format_document_prompt(text)
        return self._vector_from_bytes(prompt.encode("utf-8"))


class EmbeddingGemma2Embedder:
    """Lazy-loading local EmbeddingGemma 2 (440M text + vision, ``audio_config=None``)."""

    def __init__(
        self,
        *,
        model_id: str = DEFAULT_MODEL_ID,
        dim: int = 768,
        device: Literal["auto", "cpu", "cuda"] = "auto",
    ) -> None:
        self.model_id = model_id
        self.dim = dim
        self._preferred_device: Literal["auto", "cpu", "cuda"] = device
        self._model: object | None = None
        self._device: str = "cpu"
        self._lock = threading.Lock()

    def _load(self) -> object:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            resolved = detect_safe_torch_device(self._preferred_device)
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "Optional ML dependencies are not installed. "
                    "Run `uv sync --extra ml` inside services/hub/ or set HUB_ML_BACKEND=stub."
                ) from exc

            model_kwargs: dict[str, object] = {}
            if resolved == "cpu":
                import torch

                model_kwargs["dtype"] = torch.float32

            model = SentenceTransformer(
                self.model_id,
                device=resolved,
                config_kwargs={"audio_config": None},
                model_kwargs=model_kwargs or None,
                truncate_dim=self.dim,
            )
            self._device = resolved
            self._model = model
            return model

    def embed_image(self, image_path: Path) -> np.ndarray:
        model = self._load()
        with Image.open(image_path) as img:
            rgb = img.convert("RGB")
        vec = model.encode(  # type: ignore[attr-defined]
            {"image": rgb},
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        return l2_normalize(np.asarray(vec, dtype=np.float32).reshape(-1)[: self.dim])

    def embed_query(self, text: str) -> np.ndarray:
        model = self._load()
        cleaned = text.strip()
        if hasattr(model, "encode_query"):
            vec = model.encode_query(  # type: ignore[attr-defined]
                cleaned,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        else:
            vec = model.encode(  # type: ignore[attr-defined]
                format_query_prompt(cleaned),
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        return l2_normalize(np.asarray(vec, dtype=np.float32).reshape(-1)[: self.dim])

    def embed_document(self, text: str) -> np.ndarray:
        model = self._load()
        cleaned = text.strip()
        if hasattr(model, "encode_document"):
            vec = model.encode_document(  # type: ignore[attr-defined]
                cleaned,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        else:
            vec = model.encode(  # type: ignore[attr-defined]
                format_document_prompt(cleaned),
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        return l2_normalize(np.asarray(vec, dtype=np.float32).reshape(-1)[: self.dim])


def create_semantic_embedder(settings: HubSettings) -> SemanticEmbedder:
    if settings.ml_backend == "stub":
        return StubSemanticEmbedder(dim=settings.semantic_dim)
    return EmbeddingGemma2Embedder(dim=settings.semantic_dim, device=settings.ml_device)
