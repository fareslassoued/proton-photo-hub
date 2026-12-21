"""Local OCR extraction adapters (RapidOCR on ONNX Runtime + offline stub)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Protocol

from PIL import Image

from proton_photo_hub.config import HubSettings


class OcrEngine(Protocol):
    def extract_text(self, image_path: Path) -> str: ...


class StubOcrEngine:
    """Deterministic offline OCR engine for tests and ``stub`` ML mode."""

    def __init__(self, *, text_by_name: dict[str, str] | None = None) -> None:
        self._text_by_name = text_by_name or {}

    def extract_text(self, image_path: Path) -> str:
        with Image.open(image_path) as img:
            img.verify()
        return self._text_by_name.get(image_path.name, "")


class RapidOcrEngine:
    """Lazy-loading local RapidOCR (PP-OCR via ONNX Runtime) engine."""

    def __init__(self, *, min_confidence: float = 0.5) -> None:
        self.min_confidence = min_confidence
        self._engine: object | None = None
        self._lock = threading.Lock()

    def _load(self) -> object:
        if self._engine is not None:
            return self._engine
        with self._lock:
            if self._engine is not None:
                return self._engine
            try:
                from rapidocr import RapidOCR
            except ImportError as exc:
                raise RuntimeError(
                    "Optional OCR dependency `rapidocr` is not installed. "
                    "Run `uv sync --extra ml` inside services/hub/ or set HUB_OCR_ENABLED=false."
                ) from exc
            engine = RapidOCR()
            self._engine = engine
            return engine

    def extract_text(self, image_path: Path) -> str:
        engine = self._load()
        raw = engine(str(image_path))  # type: ignore[operator]
        lines: list[str] = []

        # RapidOCR v2/v3 returns a RapidOCROutput object with `.txts` and `.scores`.
        if hasattr(raw, "txts"):
            txts = raw.txts or ()
            scores = getattr(raw, "scores", None) or ()
            for idx, txt in enumerate(txts):
                if not isinstance(txt, str):
                    continue
                score = float(scores[idx]) if idx < len(scores) else 1.0
                cleaned = txt.strip()
                if cleaned and score >= self.min_confidence:
                    lines.append(cleaned)
            return "\n".join(lines)

        # RapidOCR v1 returns a `(results_list, elapsed)` tuple.
        items = raw[0] if isinstance(raw, tuple) else raw
        if not items:
            return ""
        for entry in items:
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            txt, score = entry[1], entry[2]
            if isinstance(txt, str) and txt.strip() and float(score) >= self.min_confidence:
                lines.append(txt.strip())
        return "\n".join(lines)


def create_ocr_engine(settings: HubSettings) -> OcrEngine:
    if settings.ml_backend == "stub" or not settings.ocr_enabled:
        return StubOcrEngine()
    return RapidOcrEngine(min_confidence=settings.ocr_min_confidence)
