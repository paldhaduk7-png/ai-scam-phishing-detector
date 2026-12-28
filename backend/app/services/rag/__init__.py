"""RAG service utilities for ScamShield (lazy exports)."""

from importlib import import_module
from typing import Any

_EXPORTS = {
    "load_pdf_documents": "app.services.rag.document_loader",
    "split_documents": "app.services.rag.text_splitter",
    "load_embedding_model": "app.services.rag.embeddings",
    "generate_embeddings": "app.services.rag.embeddings",
    "generate_query_embedding": "app.services.rag.embeddings",
    "get_rag_engine": "app.services.rag.vector_store",
    "verify_database_connection": "app.services.rag.vector_store",
    "validate_vector_table": "app.services.rag.vector_store",
    "upload_embeddings": "app.services.rag.vector_store",
    "get_document_count": "app.services.rag.vector_store",
    "retrieve_documents": "app.services.rag.retriever",
    "format_retrieved_context": "app.services.rag.retriever",
    "get_gemini_model": "app.services.rag.rag_chain",
    "build_rag_chain": "app.services.rag.rag_chain",
    "generate_threat_explanation": "app.services.rag.rag_chain",
    "redact_sensitive_info": "app.services.rag.rag_chain",
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = import_module(module_name)
    return getattr(module, name)
