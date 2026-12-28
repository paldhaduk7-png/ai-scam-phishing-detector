"""Automated tests for STEP 6 embedding generation (embeddings.py)."""

import json
import sys
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.rag.embeddings import (
    DEFAULT_CHUNKS_FILE,
    DEFAULT_EMBEDDINGS_FILE,
    DEFAULT_METADATA_FILE,
    EMBEDDING_MODEL_NAME,
    EXPECTED_DIMENSION,
    build_knowledge_base_embeddings,
    generate_embeddings,
    generate_query_embedding,
    load_embedding_model,
)

REQUIRED_METADATA_KEYS = {
    "vector_index",
    "chunk_id",
    "content",
    "source",
    "source_url",
    "page_number",
    "embedding_model",
}


def test_model_loads_once_per_process():
    model_a = load_embedding_model()
    model_b = load_embedding_model()
    assert model_a is model_b


def test_query_embedding_dimensions_dtype_and_normalization():
    query_vec = generate_query_embedding("How do I spot a fake bank phishing SMS?")
    assert query_vec.shape == (EXPECTED_DIMENSION,)
    assert query_vec.dtype == np.float32
    assert np.all(np.isfinite(query_vec))
    norm = float(np.linalg.norm(query_vec))
    assert abs(norm - 1.0) < 1e-4, f"Expected L2-normalized vector, got norm={norm}"


def test_similar_cybersecurity_sentences_have_higher_similarity():
    texts = [
        "Urgent: click this link to verify your bank account and share your OTP.",
        "Phishing SMS asking you to enter your banking password on a fake website.",
        "Bake the chocolate cake at 180 degrees Celsius for thirty minutes.",
    ]
    vectors = generate_embeddings(texts)
    assert vectors.shape == (3, EXPECTED_DIMENSION)
    assert vectors.dtype == np.float32
    assert np.all(np.isfinite(vectors))

    # Normalized vectors -> dot product equals cosine similarity
    sim_related = float(np.dot(vectors[0], vectors[1]))
    sim_unrelated = float(np.dot(vectors[0], vectors[2]))
    assert sim_related > sim_unrelated, (
        f"Expected related similarity ({sim_related:.4f}) > unrelated ({sim_unrelated:.4f})"
    )


def test_build_knowledge_base_embeddings_matches_chunks():
    chunks = json.loads(DEFAULT_CHUNKS_FILE.read_text(encoding="utf-8"))
    embeddings, metadata_records, truncated = build_knowledge_base_embeddings(
        chunks_file=DEFAULT_CHUNKS_FILE,
        embeddings_file=DEFAULT_EMBEDDINGS_FILE,
        metadata_file=DEFAULT_METADATA_FILE,
    )
    assert truncated == [], f"Expected zero truncated chunks, got: {truncated}"

    assert DEFAULT_EMBEDDINGS_FILE.is_file()
    assert DEFAULT_METADATA_FILE.is_file()

    loaded_embeddings = np.load(DEFAULT_EMBEDDINGS_FILE)
    loaded_metadata = json.loads(DEFAULT_METADATA_FILE.read_text(encoding="utf-8"))

    assert loaded_embeddings.shape == (len(chunks), EXPECTED_DIMENSION)
    assert loaded_embeddings.dtype == np.float32
    assert np.all(np.isfinite(loaded_embeddings))
    assert not np.any(np.linalg.norm(loaded_embeddings, axis=1) == 0)

    norms = np.linalg.norm(loaded_embeddings, axis=1)
    assert np.allclose(norms, 1.0, atol=1e-4)

    assert len(loaded_metadata) == len(chunks) == loaded_embeddings.shape[0]
    assert len(metadata_records) == len(chunks)

    for idx, (chunk, meta) in enumerate(zip(chunks, loaded_metadata)):
        assert set(meta.keys()) == REQUIRED_METADATA_KEYS
        assert meta["vector_index"] == idx
        assert meta["chunk_id"] == chunk["chunk_id"]
        assert meta["content"] == chunk["content"]
        assert meta["source"] == chunk["source"]
        assert meta["source_url"] == chunk["source_url"]
        assert meta["page_number"] == chunk["page_number"]
        assert meta["embedding_model"] == EMBEDDING_MODEL_NAME
