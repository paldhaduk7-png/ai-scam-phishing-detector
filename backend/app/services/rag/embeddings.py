"""
Embedding Generator for ScamShield's Cybersecurity Knowledge Base.

Converts text chunks produced in Step 5 into normalized 384-dimensional
float32 vector embeddings using Sentence Transformers
(`sentence-transformers/all-MiniLM-L6-v2`) on CPU.
"""

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sentence_transformers import SentenceTransformer

logger = logging.getLogger("scamshield.rag.embeddings")

# Resolve default paths relative to backend/
_BACKEND_DIR = Path(__file__).resolve().parents[3]
DEFAULT_CHUNKS_FILE = _BACKEND_DIR / "knowledge_base" / "chunks" / "chunks.json"
DEFAULT_EMBEDDINGS_DIR = _BACKEND_DIR / "knowledge_base" / "embeddings"
DEFAULT_EMBEDDINGS_FILE = DEFAULT_EMBEDDINGS_DIR / "embeddings.npy"
DEFAULT_METADATA_FILE = DEFAULT_EMBEDDINGS_DIR / "metadata.json"

# Embedding configuration
EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_BATCH_SIZE = 32
DEFAULT_NORMALIZE = True
EXPECTED_DIMENSION = 384
EMBEDDING_DTYPE = np.float32
DEFAULT_DEVICE = "cpu"

# Process-level singleton cache
_model_lock = threading.Lock()
_cached_model: Optional[SentenceTransformer] = None
_cached_model_name: Optional[str] = None


def load_embedding_model(
    model_name: str = EMBEDDING_MODEL_NAME,
    device: str = DEFAULT_DEVICE,
) -> SentenceTransformer:
    """
    Loads and caches the SentenceTransformer model once per process.

    Args:
        model_name: Hugging Face / Sentence Transformers model identifier.
        device: Execution device (defaults to `'cpu'`).

    Returns:
        Cached `SentenceTransformer` instance.
    """
    global _cached_model, _cached_model_name

    if _cached_model is not None and _cached_model_name == model_name:
        return _cached_model

    with _model_lock:
        if _cached_model is not None and _cached_model_name == model_name:
            return _cached_model

        start = time.perf_counter()
        logger.info("Loading embedding model '%s' on device='%s'...", model_name, device)
        try:
            model = SentenceTransformer(model_name, device=device)
        except Exception as exc:
            logger.error("Failed to load embedding model '%s': %s", model_name, exc)
            raise

        _cached_model = model
        _cached_model_name = model_name
        elapsed = time.perf_counter() - start
        dim = (
            model.get_embedding_dimension()
            if hasattr(model, "get_embedding_dimension")
            else model.get_sentence_embedding_dimension()
        )
        logger.info(
            "Embedding model loaded in %.2fs | max_seq_length=%s | dim=%s",
            elapsed,
            getattr(model, "max_seq_length", "unknown"),
            dim,
        )
        return _cached_model


def check_token_lengths(
    texts: List[str],
    model: Optional[SentenceTransformer] = None,
    chunk_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Checks tokenized lengths of texts against the model's `max_seq_length`.

    Returns a list of dicts describing any items that would be truncated.
    """
    if not texts:
        return []

    st_model = model or load_embedding_model()
    max_seq_length = getattr(st_model, "max_seq_length", None)
    tokenizer = getattr(st_model, "tokenizer", None)

    if not max_seq_length or tokenizer is None:
        logger.warning("Tokenizer or max_seq_length unavailable; skipping token-length check.")
        return []

    truncated: List[Dict[str, Any]] = []
    encoded = tokenizer(texts, add_special_tokens=True, truncation=False)
    input_ids_list = encoded.get("input_ids", [])

    for idx, token_ids in enumerate(input_ids_list):
        token_count = len(token_ids)
        if token_count > max_seq_length:
            cid = chunk_ids[idx] if chunk_ids and idx < len(chunk_ids) else f"index_{idx}"
            info = {
                "index": idx,
                "chunk_id": cid,
                "token_count": token_count,
                "max_seq_length": max_seq_length,
            }
            truncated.append(info)
            logger.warning(
                "Chunk would be truncated: chunk_id=%s | tokens=%d > max_seq_length=%d",
                cid,
                token_count,
                max_seq_length,
            )

    if truncated:
        logger.warning(
            "Token-length check: %d/%d text(s) exceed max_seq_length=%d and will be truncated by the model.",
            len(truncated),
            len(texts),
            max_seq_length,
        )
    else:
        logger.info(
            "Token-length check: all %d text(s) fit within max_seq_length=%d.",
            len(texts),
            max_seq_length,
        )

    return truncated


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
    Generates float32 normalized embeddings for a list of texts using batch processing.

    Args:
        texts: Non-empty text strings to embed.
        batch_size: Number of texts encoded per batch.
        normalize_embeddings: Whether to L2-normalize output vectors.
        model_name: Embedding model identifier.
        chunk_ids: Optional IDs matching `texts` for truncation logging.

    Returns:
        NumPy array of shape `(len(texts), 384)` with dtype `float32`.
    """
    if not texts:
        logger.warning("No texts provided to generate_embeddings(); returning empty array.")
        return np.empty((0, EXPECTED_DIMENSION), dtype=EMBEDDING_DTYPE)

    for idx, text in enumerate(texts):
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Empty or invalid text at index {idx}.")

    model = load_embedding_model(model_name=model_name, device=DEFAULT_DEVICE)
    check_token_lengths(texts, model=model, chunk_ids=chunk_ids)

    start = time.perf_counter()
    raw_vectors = model.encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=normalize_embeddings,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    vectors = np.asarray(raw_vectors, dtype=EMBEDDING_DTYPE)
    elapsed = time.perf_counter() - start

    _validate_embeddings(vectors, expected_count=len(texts))

    logger.info(
        "Generated %d embeddings | dim=%d | dtype=%s | batch_size=%d | normalized=%s | time=%.2fs",
        vectors.shape[0],
        vectors.shape[1],
        vectors.dtype,
        batch_size,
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
    Generates a single normalized float32 embedding for a search query
    using the same model and settings as document embeddings.

    Returns:
        1D NumPy array of shape `(384,)` with dtype `float32`.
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
    Loads chunks from `chunks.json`, generates embeddings in batches,
    saves `embeddings.npy` and aligned `metadata.json`.

    Returns:
        Tuple of `(embeddings_array, metadata_records, truncated_chunks)`.
    """
    src_path = Path(chunks_file) if chunks_file is not None else DEFAULT_CHUNKS_FILE
    emb_path = Path(embeddings_file) if embeddings_file is not None else DEFAULT_EMBEDDINGS_FILE
    meta_path = Path(metadata_file) if metadata_file is not None else DEFAULT_METADATA_FILE

    if not src_path.is_file():
        raise FileNotFoundError(f"Chunks file not found: {src_path}")

    chunks = json.loads(src_path.read_text(encoding="utf-8"))
    if not isinstance(chunks, list) or not chunks:
        raise ValueError(f"Chunks file is empty or invalid: {src_path}")

    texts: List[str] = []
    chunk_ids: List[str] = []
    for idx, chunk in enumerate(chunks):
        content = (chunk.get("content") or "").strip()
        if not content:
            raise ValueError(f"Chunk at index {idx} has empty content.")
        texts.append(content)
        chunk_ids.append(str(chunk.get("chunk_id", f"index_{idx}")))

    logger.info("Total chunks loaded from %s: %d", src_path.name, len(chunks))

    model = load_embedding_model(model_name=EMBEDDING_MODEL_NAME, device=DEFAULT_DEVICE)
    truncated = check_token_lengths(texts, model=model, chunk_ids=chunk_ids)

    start = time.perf_counter()
    raw_vectors = model.encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=DEFAULT_NORMALIZE,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    embeddings = np.asarray(raw_vectors, dtype=EMBEDDING_DTYPE)
    elapsed = time.perf_counter() - start

    _validate_embeddings(embeddings, expected_count=len(chunks))

    metadata_records: List[Dict[str, Any]] = []
    for vector_index, chunk in enumerate(chunks):
        metadata_records.append(
            {
                "vector_index": vector_index,
                "chunk_id": chunk["chunk_id"],
                "content": chunk["content"],
                "source": chunk["source"],
                "source_url": chunk.get("source_url"),
                "page_number": chunk.get("page_number"),
                "embedding_model": EMBEDDING_MODEL_NAME,
            }
        )

    emb_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    np.save(emb_path, embeddings)
    meta_path.write_text(
        json.dumps(metadata_records, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    logger.info(
        "Embedding pipeline complete | chunks=%d | embeddings=%d | dim=%d | dtype=%s | truncated=%d | time=%.2fs",
        len(chunks),
        embeddings.shape[0],
        embeddings.shape[1],
        embeddings.dtype,
        len(truncated),
        elapsed,
    )
    logger.info("Saved embeddings to: %s", emb_path)
    logger.info("Saved metadata to: %s", meta_path)

    return embeddings, metadata_records, truncated


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    build_knowledge_base_embeddings()
