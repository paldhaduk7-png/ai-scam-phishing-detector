"""Automated unit and optional DB integration tests for STEP 7 (vector_store.py)."""

import sys
from pathlib import Path

import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings
from app.services.rag.vector_store import (
    DEFAULT_EMBEDDINGS_FILE,
    DEFAULT_METADATA_FILE,
    EXPECTED_DIMENSION,
    _format_vector_literal,
    _normalize_rag_database_url,
    _safe_error_message,
    get_document_count,
    get_rag_engine,
    upload_embeddings,
    validate_embeddings_and_metadata,
    validate_vector_table,
    verify_database_connection,
)


def _make_normalized_vectors(count: int, dim: int = EXPECTED_DIMENSION) -> np.ndarray:
    rng = np.random.default_rng(42)
    vecs = rng.normal(size=(count, dim)).astype(np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    return vecs


def _make_metadata(count: int) -> list[dict]:
    return [
        {
            "vector_index": i,
            "chunk_id": f"doc_p001_c{i:03d}_deadbeef",
            "content": f"Cybersecurity safety tip {i}",
            "source": "rbi_beware.pdf",
            "source_url": "https://www.rbi.org.in/example.pdf",
            "page_number": 1,
            "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
        }
        for i in range(count)
    ]


def test_validate_embeddings_and_metadata_accepts_valid_inputs():
    vecs = _make_normalized_vectors(3)
    meta = _make_metadata(3)
    validate_embeddings_and_metadata(vecs, meta)


def test_validate_embeddings_rejects_bad_dimension():
    vecs = _make_normalized_vectors(2, dim=128)
    meta = _make_metadata(2)
    with pytest.raises(ValueError, match="dimension mismatch"):
        validate_embeddings_and_metadata(vecs, meta)


def test_validate_embeddings_rejects_non_finite():
    vecs = _make_normalized_vectors(2)
    vecs[0, 0] = np.nan
    meta = _make_metadata(2)
    with pytest.raises(ValueError, match="non-finite"):
        validate_embeddings_and_metadata(vecs, meta)


def test_validate_embeddings_rejects_unnormalized():
    vecs = _make_normalized_vectors(2) * 3.0
    meta = _make_metadata(2)
    with pytest.raises(ValueError, match="not L2-normalized"):
        validate_embeddings_and_metadata(vecs, meta)


def test_validate_metadata_rejects_misaligned_and_duplicate_ids():
    vecs = _make_normalized_vectors(2)
    meta_short = _make_metadata(1)
    with pytest.raises(ValueError, match="does not match"):
        validate_embeddings_and_metadata(vecs, meta_short)

    meta_dup = _make_metadata(2)
    meta_dup[1]["chunk_id"] = meta_dup[0]["chunk_id"]
    with pytest.raises(ValueError, match="Duplicate chunk_id"):
        validate_embeddings_and_metadata(vecs, meta_dup)


def test_normalize_url_and_secret_redaction():
    normalized = _normalize_rag_database_url("postgres://user:secret@host:5432/db")
    assert normalized.startswith("postgresql+")
    redacted = _safe_error_message(RuntimeError("failed postgresql://user:secret@host/db"))
    assert "secret" not in redacted
    assert "redacted" in redacted


def test_format_vector_literal():
    literal = _format_vector_literal(np.array([0.5, -0.25, 0.0], dtype=np.float32))
    assert literal.startswith("[") and literal.endswith("]")
    assert len(literal.strip("[]").split(",")) == 3


def test_get_rag_engine_requires_explicit_url():
    with pytest.raises(ValueError, match="RAG_DATABASE_URL is not configured"):
        get_rag_engine(database_url="")


@pytest.mark.skipif(
    not settings.is_rag_db_configured,
    reason="RAG_DATABASE_URL is not configured in environment.",
)
def test_supabase_pgvector_integration_idempotent():
    conn_info = verify_database_connection()
    assert conn_info["connected"] is True
    assert conn_info["pgvector_enabled"] is True

    table_info = validate_vector_table()
    assert table_info["embedding_type"] == f"vector({EXPECTED_DIMENSION})"
    assert table_info["rls_enabled"] is True

    first = upload_embeddings(
        embeddings_file=DEFAULT_EMBEDDINGS_FILE,
        metadata_file=DEFAULT_METADATA_FILE,
    )
    second = upload_embeddings(
        embeddings_file=DEFAULT_EMBEDDINGS_FILE,
        metadata_file=DEFAULT_METADATA_FILE,
    )

    assert first["missing_chunk_ids"] == []
    assert second["missing_chunk_ids"] == []
    assert first["total_db_records"] == second["total_db_records"]
    assert get_document_count() == second["total_db_records"]
