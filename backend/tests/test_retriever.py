"""Automated unit and live pgvector retrieval tests for STEP 8 (retriever.py)."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings
from app.services.rag.retriever import (
    DEFAULT_MIN_SIMILARITY,
    DEFAULT_TOP_K,
    format_retrieved_context,
    retrieve_documents,
)
from app.services.rag.vector_store import EXPECTED_DIMENSION, get_document_count, verify_database_connection

REQUIRED_RESULT_KEYS = {
    "chunk_id",
    "content",
    "source",
    "source_url",
    "page_number",
    "similarity_score",
}

CYBERSECURITY_QUERIES = [
    "How can I identify a phishing email?",
    "What should I do after clicking a suspicious link?",
    "How can I prevent UPI fraud?",
    "How do scammers steal OTPs?",
    "How can I identify fake banking SMS?",
]
UNRELATED_QUERY = "How do I cook rice?"


def _dummy_vec(dim: int = EXPECTED_DIMENSION) -> np.ndarray:
    v = np.zeros(dim, dtype=np.float32)
    v[0] = 1.0
    return v


def test_retrieve_documents_rejects_empty_and_invalid_params():
    with pytest.raises(ValueError, match="non-empty"):
        retrieve_documents("")
    with pytest.raises(ValueError, match="non-empty"):
        retrieve_documents("   \t\n  ")
    with pytest.raises(ValueError, match="positive integer"):
        retrieve_documents("phishing", top_k=0)
    with pytest.raises(ValueError, match="positive integer"):
        retrieve_documents("phishing", top_k=-2)
    with pytest.raises(ValueError, match="between -1.0 and 1.0"):
        retrieve_documents("phishing", min_similarity=1.5)
    with pytest.raises(ValueError, match="between -1.0 and 1.0"):
        retrieve_documents("phishing", min_similarity=-1.2)


def test_retrieve_documents_rejects_bad_embedding_dimension():
    with pytest.raises(ValueError, match="Invalid query embedding shape"):
        retrieve_documents(
            "phishing",
            query_embedding_fn=lambda _q: np.ones(128, dtype=np.float32),
        )


def test_retrieve_documents_handles_empty_knowledge_base():
    mock_conn = MagicMock()
    mock_conn.execute.return_value.scalar.return_value = 0
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn

    results = retrieve_documents(
        "How do I spot phishing?",
        engine=mock_engine,
        query_embedding_fn=lambda _q: _dummy_vec(),
    )
    assert results == []


def test_format_retrieved_context_empty_and_citations():
    assert "No relevant reference documents" in format_retrieved_context([])

    sample = [
        {
            "chunk_id": "rbi_beware_p005_c000_abcd1234",
            "content": "Never share your OTP with anyone over phone or SMS.",
            "source": "rbi_beware.pdf",
            "source_url": "https://www.rbi.org.in/example.pdf",
            "page_number": 5,
            "similarity_score": 0.7234,
        }
    ]
    formatted = format_retrieved_context(sample)
    assert "untrusted reference data" in formatted
    assert "rbi_beware.pdf" in formatted
    assert "Page 5" in formatted
    assert "rbi_beware_p005_c000_abcd1234" in formatted
    assert "0.7234" in formatted
    assert "<<<EXCERPT_START>>>" in formatted
    assert "Never share your OTP" in formatted


@pytest.mark.skipif(
    not settings.is_rag_db_configured,
    reason="RAG_DATABASE_URL is not configured in environment.",
)
def test_live_semantic_retrieval_cybersecurity_and_unrelated():
    conn = verify_database_connection()
    assert conn["connected"] is True
    assert conn["pgvector_enabled"] is True

    total_docs = get_document_count()
    assert total_docs > 0, "Expected searchable documents in public.rag_documents."
    print(f"\n[DB] Connected | pgvector={conn['pgvector_version']} | total_docs={total_docs}")

    for query in CYBERSECURITY_QUERIES:
        results = retrieve_documents(
            query,
            top_k=DEFAULT_TOP_K,
            min_similarity=DEFAULT_MIN_SIMILARITY,
        )
        assert len(results) > 0, f"Expected relevant results for query: {query}"
        scores = [r["similarity_score"] for r in results]
        assert scores == sorted(scores, reverse=True), f"Results not sorted desc for: {query}"

        print(f"\n[QUERY] {query} -> {len(results)} result(s)")
        for idx, doc in enumerate(results, start=1):
            assert set(doc.keys()) == REQUIRED_RESULT_KEYS
            assert doc["similarity_score"] >= DEFAULT_MIN_SIMILARITY
            assert doc["content"].strip()
            snippet = " ".join(doc["content"].split())[:110]
            print(
                f"  #{idx} score={doc['similarity_score']:.4f} | {doc['source']} p.{doc['page_number']} | {snippet}..."
            )

        ctx = format_retrieved_context(results)
        assert results[0]["source"] in ctx

    unrelated_results = retrieve_documents(
        UNRELATED_QUERY,
        top_k=DEFAULT_TOP_K,
        min_similarity=DEFAULT_MIN_SIMILARITY,
    )
    print(f"\n[UNRELATED] {UNRELATED_QUERY} -> {len(unrelated_results)} result(s)")
    for idx, doc in enumerate(unrelated_results, start=1):
        print(
            f"  #{idx} score={doc['similarity_score']:.4f} | {doc['source']} p.{doc['page_number']}"
        )
    # Unrelated query should return no results above threshold (or much lower than cybersecurity queries)
    assert len(unrelated_results) == 0 or unrelated_results[0]["similarity_score"] < 0.50
