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
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal, Protocol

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

    def embed_images(self, image_paths: list[Path]) -> list[np.ndarray]:
        return [self.embed_image(image_path) for image_path in image_paths]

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
        self._autocast_dtype: Any = None
        self._lock = threading.Lock()

    @contextmanager
    def _inference_context(self) -> Iterator[None]:
        try:
            import torch
        except ImportError:  # pragma: no cover - optional ML dependency
            yield
            return
        with torch.no_grad():
            if self._device == "cuda" and self._autocast_dtype is not None:
                with torch.autocast(device_type="cuda", dtype=self._autocast_dtype):
                    yield
            else:
                yield

    @staticmethod
    def _to_numpy(value: object) -> np.ndarray:
        if hasattr(value, "detach"):
            value = value.detach()  # type: ignore[union-attr]
        if hasattr(value, "cpu"):
            value = value.cpu()  # type: ignore[union-attr]
        if hasattr(value, "float") and not isinstance(value, np.ndarray):
            value = value.float()  # type: ignore[union-attr]
        if hasattr(value, "numpy") and not isinstance(value, np.ndarray):
            value = value.numpy()  # type: ignore[union-attr]
        return np.asarray(value, dtype=np.float32)

    @staticmethod
    def _resolve_processor(model: object) -> object:
        processor = getattr(model, "processor", None)
        if processor is not None:
            return processor
        first_module: object | None = None
        try:
            first_module = model[0]  # type: ignore[index]
        except (TypeError, IndexError, KeyError):
            pass
        for candidate in (
            getattr(first_module, "processor", None) if first_module is not None else None,
            getattr(model, "_processor", None),
        ):
            if candidate is not None:
                return candidate
        raise RuntimeError("Embedding model does not expose an image processor")

    @staticmethod
    def _resolve_encoder(model: object) -> object:
        try:
            first_module = model[0]  # type: ignore[index]
        except (TypeError, IndexError, KeyError):
            first_module = None
        for candidate in (
            getattr(first_module, "auto_model", None) if first_module is not None else None,
            getattr(model, "auto_model", None),
        ):
            if candidate is not None:
                return candidate
        if callable(model):
            return model
        if first_module is not None:
            return first_module
        raise RuntimeError("Embedding model does not expose a callable encoder")

    def _decode_image(self, image_path: Path) -> Image.Image:
        with Image.open(image_path) as img:
            return img.convert("RGB")

    def _embed_decoded_images(
        self, model: object, images: list[Image.Image]
    ) -> list[np.ndarray]:
        processor = self._resolve_processor(model)
        encoder = self._resolve_encoder(model)
        raw_inputs = processor(images=images, return_tensors="pt")  # type: ignore[operator]
        if hasattr(raw_inputs, "items"):
            inputs = dict(raw_inputs.items())  # type: ignore[union-attr]
        else:
            inputs = dict(raw_inputs)  # type: ignore[arg-type]
        device = getattr(model, "device", self._device)
        moved_inputs: dict[str, object] = {}
        for key, value in inputs.items():
            if hasattr(value, "to"):
                try:
                    value = value.to(device)  # type: ignore[union-attr]
                except (RuntimeError, TypeError, ValueError):
                    pass
            moved_inputs[key] = value
        with self._inference_context():
            try:
                outputs = encoder(**moved_inputs)  # type: ignore[operator]
            except TypeError:
                outputs = encoder(moved_inputs)  # type: ignore[operator]
        hidden: object = outputs
        if hasattr(outputs, "last_hidden_state"):
            hidden = outputs.last_hidden_state  # type: ignore[union-attr]
        elif hasattr(outputs, "token_embeddings"):
            hidden = outputs.token_embeddings  # type: ignore[union-attr]
        elif isinstance(outputs, dict):
            hidden = outputs.get("last_hidden_state", outputs.get("token_embeddings"))
        elif isinstance(outputs, (tuple, list)) and outputs:
            hidden = outputs[0]
        if hidden is None:
            raise RuntimeError("Batch image embedding returned no hidden states")
        array = self._to_numpy(hidden)
        if array.ndim == 1:
            array = array.reshape(1, -1)
        if array.ndim == 3:
            attention_mask = moved_inputs.get("attention_mask")
            if attention_mask is not None:
                mask = self._to_numpy(attention_mask)
            else:
                mask = None
            if mask is not None and mask.shape[:2] == array.shape[:2]:
                weights = mask.reshape(array.shape[0], array.shape[1], 1)
                denom = np.clip(weights.sum(axis=1), 1e-9, None)
                pooled = (array * weights).sum(axis=1) / denom
            else:
                pooled = array.mean(axis=1)
        elif array.ndim == 2:
            pooled = array
        else:
            raise RuntimeError(f"Unexpected batch embedding shape: {array.shape}")
        if pooled.shape[0] != len(images):
            raise RuntimeError(
                f"Batch embedding returned {pooled.shape[0]} rows for {len(images)} images"
            )
        pooled = pooled[:, : self.dim]
        return [
            l2_normalize(np.asarray(row, dtype=np.float32))
            for row in pooled
        ]

    def _encode_single_image(self, model: object, rgb: Image.Image) -> np.ndarray:
        with self._inference_context():
            vec = model.encode(  # type: ignore[attr-defined]
                {"image": rgb},
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        return l2_normalize(np.asarray(vec, dtype=np.float32).reshape(-1)[: self.dim])

    def _encode_image_batch(self, model: object, images: list[Image.Image]) -> list[np.ndarray]:
        """Encode decoded images as one padded batch of independent samples.

        SentenceTransformer ``encode`` keeps each ``{"image": ...}`` input as its own
        sample; calling the raw processor with a flat image list would instead pack every
        image into a single multimodal sample.
        """
        if not hasattr(model, "encode"):
            return self._embed_decoded_images(model, images)
        with self._inference_context():
            matrix = model.encode(  # type: ignore[attr-defined]
                [{"image": img} for img in images],
                batch_size=len(images),
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        array = np.asarray(matrix, dtype=np.float32)
        if array.ndim == 1:
            array = array.reshape(1, -1)
        if array.shape[0] != len(images):
            raise RuntimeError(
                f"Batch embedding returned {array.shape[0]} rows for {len(images)} images"
            )
        return [l2_normalize(row[: self.dim]) for row in array]

    @staticmethod
    def _release_cuda_cache() -> None:
        try:
            import torch
        except ImportError:  # pragma: no cover - optional ML dependency
            return
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    def embed_images(self, image_paths: list[Path]) -> list[np.ndarray]:
        if not image_paths:
            return []
        model = self._load()
        # Decode errors (corrupt/unreadable files) propagate so the indexer can isolate
        # the bad item without re-encoding its neighbours twice.
        workers = min(4, len(image_paths))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            images = list(pool.map(self._decode_image, image_paths))
        try:
            return self._encode_image_batch(model, images)
        except (ValueError, RuntimeError) as exc:
            logger.warning("Batch image embedding failed (%s); falling back per item.", exc)
            self._release_cuda_cache()
            if not hasattr(model, "encode"):
                return [self.embed_image(image_path) for image_path in image_paths]
            return [self._encode_single_image(model, img) for img in images]

    def _load(self) -> object:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            resolved = detect_safe_torch_device(self._preferred_device)
            try:
                import torch
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "Optional ML dependencies are not installed. "
                    "Run `uv sync --extra ml` inside services/hub/ or set HUB_ML_BACKEND=stub."
                ) from exc

            model_kwargs: dict[str, object] = {}
            if resolved == "cpu":
                model_kwargs["dtype"] = torch.float32
                self._autocast_dtype = None
            elif torch.cuda.is_bf16_supported():
                self._autocast_dtype = torch.bfloat16
            else:
                # Pre-Ampere GPUs: keep fp32 master weights (not the checkpoint's bf16)
                # and let fp16 autocast handle the fast paths.
                model_kwargs["dtype"] = torch.float32
                self._autocast_dtype = torch.float16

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
        return self._encode_single_image(model, rgb)

    def embed_query(self, text: str) -> np.ndarray:
        model = self._load()
        cleaned = text.strip()
        with self._inference_context():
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
        with self._inference_context():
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
