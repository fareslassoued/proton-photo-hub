"""Local multimodal semantic embedding, face detection, and clustering pipeline."""

from proton_photo_hub.ml.clustering import FaceClusteringService
from proton_photo_hub.ml.embeddings import (
    EmbeddingGemma2Embedder,
    SemanticEmbedder,
    StubSemanticEmbedder,
    create_semantic_embedder,
)
from proton_photo_hub.ml.faces import (
    DetectedFace,
    FaceAnalyzer,
    InsightFaceAnalyzer,
    StubFaceAnalyzer,
    create_face_analyzer,
)
from proton_photo_hub.ml.indexer import IndexBatchResult, VisualIndexer

__all__ = [
    "DetectedFace",
    "EmbeddingGemma2Embedder",
    "FaceAnalyzer",
    "FaceClusteringService",
    "IndexBatchResult",
    "InsightFaceAnalyzer",
    "SemanticEmbedder",
    "StubFaceAnalyzer",
    "StubSemanticEmbedder",
    "VisualIndexer",
    "create_face_analyzer",
    "create_semantic_embedder",
]
