"""
Lightweight API-based Embedding Generator for ScamShield RAG.

Uses Google Gemini Embeddings (`models/gemini-embedding-001`, 384 dimensions)
over HTTPS so the backend requires zero PyTorch / Sentence Transformers RAM
and runs comfortably within Render Free Tier (512 MB).
"""

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.config import settings

logger = logging.getLogger("scamshield.rag.embeddings")

# Resolve default paths relative to backend/
_BACKEND_DIR = Path(__file__).resolve().parents[3]
DEFAULT_CHUNKS_FILE = _BACKEND_DIR / "knowledge_base" / "chunks" / "chunks.json"
DEFAULT_EMBEDDINGS_DIR = _BACKEND_DIR / "knowledge_base" / "embeddings"
DEFAULT_EMBEDDINGS_FILE = DEFAULT_EMBEDDINGS_DIR / "embeddings.npy"
DEFAULT_METADATA_FILE = DEFAULT_EMBEDDINGS_DIR / "metadata.json"

EMBEDDING_MODEL_NAME = settings.gemini_embedding_model or "models/gemini-embedding-001"
DEFAULT_BATCH_SIZE = 32
DEFAULT_NORMALIZE = True
EXPECTED_DIMENSION = 384
EMBEDDING_DTYPE = np.float32

_client_lock = threading.Lock()
_cached_client: Optional[Any] = None
_cached_key: Optional[str] = None


def load_embedding_model(api_key: Optional[str] = None) -> Any:
    """
    Returns a cached Google GenAI client using the existing GOOGLE_API_KEY.
    Zero heavy ML libraries are loaded into RAM.
    """
    global _cached_client, _cached_key

    resolved_key = api_key if api_key is not None else settings.google_api_key
    if not resolved_key:
        raise ValueError("GOOGLE_API_KEY is not configured for Gemini embeddings.")

    if _cached_client is not None and _cached_key == resolved_key:
        return _cached_client

    with _client_lock:
        if _cached_client is not None and _cached_key == resolved_key:
            return _cached_client

        from google import genai

        client = genai.Client(api_key=resolved_key)
        _cached_client = client
        _cached_key = resolved_key
        logger.info("Initialized Gemini embedding client (model=%s, dim=%d).", EMBEDDING_MODEL_NAME, EXPECTED_DIMENSION)
        return _cached_client


def _l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """L2-normalizes a 2D float32 array row-wise."""
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("Embeddings contain one or more zero-norm vectors.")
    return (vectors / norms).astype(EMBEDDING_DTYPE)


def _validate_embeddings(vectors: np.ndarray, expected_count: int) -> None:
    """Validates embedding array shape, count, dtype, finiteness, and non-zero norms."""
    if vectors.ndim != 2:
        raise ValueError(f"Expected 2D embedding array, got shape {vectors.shape}")
    if vectors.shape[0] != expected_count:
        raise ValueError(f"Embedding count mismatch: expected {expected_count}, got {vectors.shape[0]}")
    if vectors.shape[1] != EXPECTED_DIMENSION:
        raise ValueError(
            f"Unexpected embedding dimension: expected {EXPECTED_DIMENSION}, got {vectors.shape[1]}"
        )
    if vectors.dtype != EMBEDDING_DTYPE:
        raise ValueError(f"Unexpected dtype: expected {EMBEDDING_DTYPE}, got {vectors.dtype}")
    if not np.all(np.isfinite(vectors)):
        raise ValueError("Embeddings contain non-finite values (NaN or Inf).")
    norms = np.linalg.norm(vectors, axis=1)
    if np.any(norms == 0):
        raise ValueError("Embeddings contain one or more zero-norm vectors.")


def generate_embeddings(
    texts: List[str],
    batch_size: int = DEFAULT_BATCH_SIZE,
    normalize_embeddings: bool = DEFAULT_NORMALIZE,
    model_name: str = EMBEDDING_MODEL_NAME,
    chunk_ids: Optional[List[str]] = None,
) -> np.ndarray:
    """
    Generates normalized 384-dim float32 embeddings using Gemini Embeddings API.
    """
    if not texts:
        logger.warning("No texts provided to generate_embeddings(); returning empty array.")
        return np.empty((0, EXPECTED_DIMENSION), dtype=EMBEDDING_DTYPE)

    for idx, text in enumerate(texts):
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Empty or invalid text at index {idx}.")

    from google.genai import types

    client = load_embedding_model()
    start = time.perf_counter()
    all_vecs: List[List[float]] = []

    for start_idx in range(0, len(texts), batch_size):
        batch = texts[start_idx : start_idx + batch_size]
        resp = client.models.embed_content(
            model=model_name,
            contents=batch,
            config=types.EmbedContentConfig(output_dimensionality=EXPECTED_DIMENSION),
        )
        for emb in resp.embeddings:
            all_vecs.append(list(emb.values))

    vectors = np.asarray(all_vecs, dtype=EMBEDDING_DTYPE)
    if normalize_embeddings:
        vectors = _l2_normalize(vectors)

    elapsed = time.perf_counter() - start
    _validate_embeddings(vectors, expected_count=len(texts))

    logger.info(
        "Generated %d Gemini embeddings | model=%s | dim=%d | dtype=%s | normalized=%s | time=%.2fs",
        vectors.shape[0],
        model_name,
        vectors.shape[1],
        vectors.dtype,
        normalize_embeddings,
        elapsed,
    )
    return vectors


def generate_query_embedding(
    query: str,
    normalize_embeddings: bool = DEFAULT_NORMALIZE,
    model_name: str = EMBEDDING_MODEL_NAME,
) -> np.ndarray:
    """
    Generates a single normalized 384-dim float32 embedding for a search query.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Query must be a non-empty string.")

    vectors = generate_embeddings(
        [query.strip()],
        batch_size=1,
        normalize_embeddings=normalize_embeddings,
        model_name=model_name,
        chunk_ids=["query"],
    )
    return vectors[0]


def build_knowledge_base_embeddings(
    chunks_file: Optional[Path | str] = None,
    embeddings_file: Optional[Path | str] = None,
    metadata_file: Optional[Path | str] = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> Tuple[np.ndarray, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Loads chunks from `chunks.json`, generates 384-dim Gemini embeddings,
    and saves `embeddings.npy` and aligned `metadata.json`.
    """
    src_path = Path(chunks_file) if chunks_file is not None else DEFAULT_CHUNKS_FILE
    emb_path = Path(embeddings_file) if embeddings_file is not None else DEFAULT_EMBEDDINGS_FILE
    meta_path = Path(metadata_file) if metadata_file is not None else DEFAULT_METADATA_FILE

    if not src_path.is_file():
        raise FileNotFoundError(f"Chunks file not found: {src_path}")

    chunks = json.loads(src_path.read_text(encoding="utf-8"))
    if not isinstance(chunks, list) or not chunks:
        raise ValueError(f"Chunks file is empty or invalid: {src_path}")

    texts = [(chunk.get("content") or "").strip() for chunk in chunks]
    chunk_ids = [str(chunk.get("chunk_id", f"index_{idx}")) for idx, chunk in enumerate(chunks)]

    embeddings = generate_embeddings(
        texts,
        batch_size=batch_size,
        normalize_embeddings=DEFAULT_NORMALIZE,
        model_name=EMBEDDING_MODEL_NAME,
        chunk_ids=chunk_ids,
    )

    metadata_records: List[Dict[str, Any]] = [
        {
            "vector_index": vector_index,
            "chunk_id": chunk["chunk_id"],
            "content": chunk["content"],
            "source": chunk["source"],
            "source_url": chunk.get("source_url"),
            "page_number": chunk.get("page_number"),
            "embedding_model": EMBEDDING_MODEL_NAME,
        }
        for vector_index, chunk in enumerate(chunks)
    ]

    emb_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    np.save(emb_path, embeddings)
    meta_path.write_text(json.dumps(metadata_records, indent=2, ensure_ascii=False), encoding="utf-8")

    logger.info("Saved %d Gemini embeddings to %s and %s.", len(chunks), emb_path, meta_path)
    return embeddings, metadata_records, []


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    build_knowledge_base_embeddings()
