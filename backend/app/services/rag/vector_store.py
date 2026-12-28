"""
pgvector Vector Store for ScamShield's Cybersecurity Knowledge Base.

Connects to an explicitly configured Supabase PostgreSQL database with
`pgvector` (`RAG_DATABASE_URL`), validates table schema/RLS status and
embedding integrity, and upserts chunk embeddings into `public.rag_documents`
using parameterized SQL and batched transactions.
"""

import json
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.config import settings

logger = logging.getLogger("scamshield.rag.vector_store")

# Resolve default artifact paths relative to backend/
_BACKEND_DIR = Path(__file__).resolve().parents[3]
DEFAULT_EMBEDDINGS_FILE = _BACKEND_DIR / "knowledge_base" / "embeddings" / "embeddings.npy"
DEFAULT_METADATA_FILE = _BACKEND_DIR / "knowledge_base" / "embeddings" / "metadata.json"

EXPECTED_DIMENSION = 384
DEFAULT_BATCH_SIZE = 50
TABLE_SCHEMA = "public"
TABLE_NAME = "rag_documents"
FULL_TABLE_NAME = f"{TABLE_SCHEMA}.{TABLE_NAME}"
REQUIRED_COLUMNS: Set[str] = {
    "chunk_id",
    "content",
    "source",
    "source_url",
    "page_number",
    "embedding",
}

_engine_lock = threading.Lock()
_cached_engine: Optional[Engine] = None
_cached_url_fingerprint: Optional[str] = None


def _normalize_rag_database_url(raw_url: str) -> str:
    """
    Normalizes a PostgreSQL connection URL for SQLAlchemy compatibility.
    Prefers psycopg (v3) if installed, otherwise falls back to psycopg2.
    """
    cleaned = raw_url.strip().strip("'").strip('"')
    if not cleaned:
        raise ValueError("RAG_DATABASE_URL is empty.")

    if cleaned.startswith("postgres://"):
        cleaned = cleaned.replace("postgres://", "postgresql://", 1)

    if cleaned.startswith("postgresql://") and not cleaned.startswith("postgresql+"):
        try:
            import psycopg  # noqa: F401

            cleaned = cleaned.replace("postgresql://", "postgresql+psycopg://", 1)
        except ImportError:
            try:
                import psycopg2  # noqa: F401

                cleaned = cleaned.replace("postgresql://", "postgresql+psycopg2://", 1)
            except ImportError as exc:
                raise RuntimeError(
                    "No PostgreSQL driver installed. Install 'psycopg[binary]' or 'psycopg2-binary'."
                ) from exc

    return cleaned


def _format_vector_literal(vec: np.ndarray) -> str:
    """Formats a 1D float32 vector as a pgvector literal string '[v1,v2,...]'."""
    return "[" + ",".join(f"{float(x):.8f}" for x in vec) + "]"


def _safe_error_message(exc: Exception) -> str:
    """Returns a concise exception summary without risking leaking credentials."""
    msg = f"{type(exc).__name__}"
    raw = str(exc)
    if "postgresql://" in raw or "postgresql+" in raw or "postgres://" in raw or "@" in raw:
        return f"{msg} (connection details redacted)"
    first_line = raw.splitlines()[0] if raw else ""
    return f"{msg}: {first_line[:240]}" if first_line else msg


def get_rag_engine(database_url: Optional[str] = None) -> Engine:
    """
    Returns a cached SQLAlchemy Engine for `RAG_DATABASE_URL`.

    Requires an explicitly configured RAG database URL (never falls back to
    the primary application `DATABASE_URL`).
    """
    global _cached_engine, _cached_url_fingerprint

    raw_url = database_url if database_url is not None else settings.rag_database_url
    if not raw_url:
        raise ValueError(
            "RAG_DATABASE_URL is not configured. Set RAG_DATABASE_URL in backend/.env "
            "before connecting to the pgvector database."
        )

    normalized_url = _normalize_rag_database_url(raw_url)
    # Use a non-reversible fingerprint so secrets are never stored in debug logs
    import hashlib

    fingerprint = hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()[:16]

    if _cached_engine is not None and _cached_url_fingerprint == fingerprint:
        return _cached_engine

    with _engine_lock:
        if _cached_engine is not None and _cached_url_fingerprint == fingerprint:
            return _cached_engine

        engine = create_engine(
            normalized_url,
            pool_pre_ping=True,
            future=True,
        )
        _cached_engine = engine
        _cached_url_fingerprint = fingerprint
        logger.info("Initialized SQLAlchemy RAG engine (dialect=%s, driver=%s).", engine.dialect.name, engine.dialect.driver)
        return _cached_engine


def verify_database_connection(engine: Optional[Engine] = None) -> Dict[str, Any]:
    """
    Verifies database connectivity, current database role, and pgvector extension.
    """
    rag_engine = engine or get_rag_engine()
    try:
        with rag_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            role = conn.execute(text("SELECT current_user")).scalar()
            ext_version = conn.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            ).scalar()
    except Exception as exc:
        logger.error("RAG database connection failed: %s", _safe_error_message(exc))
        raise

    if not ext_version:
        logger.warning("pgvector extension ('vector') is not enabled in the target database.")
    else:
        logger.info(
            "RAG database connection OK | role=%s | pgvector_version=%s",
            role,
            ext_version,
        )

    return {
        "connected": True,
        "role": role,
        "pgvector_enabled": bool(ext_version),
        "pgvector_version": ext_version,
    }


def validate_vector_table(engine: Optional[Engine] = None) -> Dict[str, Any]:
    """
    Validates that `public.rag_documents` exists with required columns,
    a `vector(384)` embedding column, and reports RLS status.
    """
    rag_engine = engine or get_rag_engine()
    with rag_engine.connect() as conn:
        table_info = conn.execute(
            text(
                """
                SELECT c.relrowsecurity, c.relforcerowsecurity
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = :schema AND c.relname = :table
                """
            ),
            {"schema": TABLE_SCHEMA, "table": TABLE_NAME},
        ).fetchone()

        if table_info is None:
            raise ValueError(f"Table '{FULL_TABLE_NAME}' does not exist in the RAG database.")

        rls_enabled = bool(table_info[0])
        rls_forced = bool(table_info[1])

        col_rows = conn.execute(
            text(
                """
                SELECT a.attname AS column_name,
                       format_type(a.atttypid, a.atttypmod) AS formatted_type
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = :schema
                  AND c.relname = :table
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                """
            ),
            {"schema": TABLE_SCHEMA, "table": TABLE_NAME},
        ).fetchall()

        columns = {row[0]: row[1] for row in col_rows}
        missing_cols = sorted(REQUIRED_COLUMNS - set(columns.keys()))
        if missing_cols:
            raise ValueError(
                f"Table '{FULL_TABLE_NAME}' is missing required column(s): {missing_cols}"
            )

        embedding_type = str(columns.get("embedding", "")).lower()
        if embedding_type != f"vector({EXPECTED_DIMENSION})":
            raise ValueError(
                f"Unexpected embedding column type in '{FULL_TABLE_NAME}': "
                f"expected 'vector({EXPECTED_DIMENSION})', got '{embedding_type}'."
            )

        # Check that chunk_id has a unique constraint or primary key for ON CONFLICT upsert
        unique_constraint = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM pg_index i
                JOIN pg_class c ON c.oid = i.indrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = ANY(i.indkey)
                WHERE n.nspname = :schema
                  AND c.relname = :table
                  AND i.indisunique
                  AND a.attname = 'chunk_id'
                """
            ),
            {"schema": TABLE_SCHEMA, "table": TABLE_NAME},
        ).scalar()

        if not unique_constraint:
            raise ValueError(
                f"Column 'chunk_id' in '{FULL_TABLE_NAME}' requires a UNIQUE or PRIMARY KEY constraint "
                "for ON CONFLICT (chunk_id) DO UPDATE."
            )

    if not rls_enabled:
        logger.warning("Row Level Security (RLS) is NOT enabled on %s.", FULL_TABLE_NAME)
    else:
        logger.info(
            "Validated table %s | embedding=%s | rls_enabled=%s | rls_forced=%s",
            FULL_TABLE_NAME,
            embedding_type,
            rls_enabled,
            rls_forced,
        )

    return {
        "table": FULL_TABLE_NAME,
        "columns": columns,
        "embedding_type": embedding_type,
        "rls_enabled": rls_enabled,
        "rls_forced": rls_forced,
        "chunk_id_unique": True,
    }


def validate_embeddings_and_metadata(
    embeddings: np.ndarray,
    metadata: List[Dict[str, Any]],
    expected_dimension: int = EXPECTED_DIMENSION,
) -> None:
    """
    Validates embedding dimensions, dtype, finiteness, normalization,
    metadata alignment, and unique chunk IDs before database insertion.
    """
    if embeddings.ndim != 2:
        raise ValueError(f"Expected 2D embeddings array, got shape {embeddings.shape}.")
    if embeddings.shape[1] != expected_dimension:
        raise ValueError(
            f"Embedding dimension mismatch: expected {expected_dimension}, got {embeddings.shape[1]}."
        )
    if embeddings.dtype != np.float32:
        raise ValueError(f"Expected float32 embeddings, got {embeddings.dtype}.")
    if not np.all(np.isfinite(embeddings)):
        raise ValueError("Embeddings contain non-finite values (NaN or Inf).")

    norms = np.linalg.norm(embeddings, axis=1)
    if np.any(norms == 0):
        raise ValueError("Embeddings contain zero-norm vectors.")
    if not np.allclose(norms, 1.0, atol=1e-3):
        raise ValueError(
            f"Embeddings are not L2-normalized (norm range: {norms.min():.6f}..{norms.max():.6f})."
        )

    if len(metadata) != embeddings.shape[0]:
        raise ValueError(
            f"Metadata count ({len(metadata)}) does not match embedding count ({embeddings.shape[0]})."
        )

    seen_ids: Set[str] = set()
    for idx, record in enumerate(metadata):
        chunk_id = (record.get("chunk_id") or "").strip()
        if not chunk_id:
            raise ValueError(f"Metadata record at index {idx} has an empty chunk_id.")
        if chunk_id in seen_ids:
            raise ValueError(f"Duplicate chunk_id detected in metadata: '{chunk_id}'.")
        seen_ids.add(chunk_id)

        vec_idx = record.get("vector_index")
        if vec_idx is not None and vec_idx != idx:
            raise ValueError(
                f"Metadata alignment error at index {idx}: vector_index={vec_idx}."
            )

        content = (record.get("content") or "").strip()
        if not content:
            raise ValueError(f"Metadata record '{chunk_id}' has empty content.")


def get_document_count(engine: Optional[Engine] = None) -> int:
    """Returns the total number of rows currently stored in `public.rag_documents`."""
    rag_engine = engine or get_rag_engine()
    with rag_engine.connect() as conn:
        count = conn.execute(text(f"SELECT COUNT(*) FROM {FULL_TABLE_NAME}")).scalar()
    return int(count or 0)


def upload_embeddings(
    embeddings_file: Optional[Path | str] = None,
    metadata_file: Optional[Path | str] = None,
    engine: Optional[Engine] = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> Dict[str, Any]:
    """
    Loads `embeddings.npy` and `metadata.json`, validates them, and upserts
    all records into `public.rag_documents` inside batched transactions using
    parameterized SQL and `ON CONFLICT (chunk_id) DO UPDATE`.

    Also verifies post-upload counts and reports any stale chunk IDs present
    in the database without deleting them.
    """
    emb_path = Path(embeddings_file) if embeddings_file is not None else DEFAULT_EMBEDDINGS_FILE
    meta_path = Path(metadata_file) if metadata_file is not None else DEFAULT_METADATA_FILE

    if not emb_path.is_file():
        raise FileNotFoundError(f"Embeddings file not found: {emb_path}")
    if not meta_path.is_file():
        raise FileNotFoundError(f"Metadata file not found: {meta_path}")

    embeddings = np.load(emb_path)
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, list):
        raise ValueError(f"Metadata file must contain a JSON list: {meta_path}")

    validate_embeddings_and_metadata(embeddings, metadata)

    rag_engine = engine or get_rag_engine()
    conn_status = verify_database_connection(rag_engine)
    table_status = validate_vector_table(rag_engine)

    upsert_sql = text(
        f"""
        INSERT INTO {FULL_TABLE_NAME}
            (chunk_id, content, source, source_url, page_number, embedding)
        VALUES
            (:chunk_id, :content, :source, :source_url, :page_number, CAST(:embedding AS vector))
        ON CONFLICT (chunk_id) DO UPDATE SET
            content = EXCLUDED.content,
            source = EXCLUDED.source,
            source_url = EXCLUDED.source_url,
            page_number = EXCLUDED.page_number,
            embedding = EXCLUDED.embedding
        """
    )

    rows: List[Dict[str, Any]] = []
    intended_ids: Set[str] = set()
    for idx, record in enumerate(metadata):
        chunk_id = record["chunk_id"]
        intended_ids.add(chunk_id)
        rows.append(
            {
                "chunk_id": chunk_id,
                "content": record["content"],
                "source": record.get("source"),
                "source_url": record.get("source_url"),
                "page_number": record.get("page_number"),
                "embedding": _format_vector_literal(embeddings[idx]),
            }
        )

    total_uploaded = 0
    for start in range(0, len(rows), batch_size):
        batch = rows[start : start + batch_size]
        with rag_engine.begin() as conn:
            conn.execute(upsert_sql, batch)
        total_uploaded += len(batch)
        logger.info("Upserted batch %d..%d (%d/%d).", start, start + len(batch) - 1, total_uploaded, len(rows))

    with rag_engine.connect() as conn:
        db_ids_rows = conn.execute(text(f"SELECT chunk_id FROM {FULL_TABLE_NAME}")).fetchall()
    db_ids: Set[str] = {str(r[0]) for r in db_ids_rows}
    total_db_records = len(db_ids)

    missing_ids = sorted(intended_ids - db_ids)
    stale_ids = sorted(db_ids - intended_ids)

    if missing_ids:
        logger.error("Upload verification mismatch: %d intended chunk_id(s) missing in DB.", len(missing_ids))
    if stale_ids:
        logger.warning(
            "Found %d stale chunk_id(s) in %s not present in metadata.json (NOT deleted): %s",
            len(stale_ids),
            FULL_TABLE_NAME,
            stale_ids[:10],
        )

    logger.info(
        "Vector store upload complete | uploaded=%d | db_total=%d | missing=%d | stale=%d | rls_enabled=%s",
        total_uploaded,
        total_db_records,
        len(missing_ids),
        len(stale_ids),
        table_status["rls_enabled"],
    )

    return {
        "connection": conn_status,
        "table": table_status,
        "total_chunks_uploaded": total_uploaded,
        "total_db_records": total_db_records,
        "embedding_dimension": int(embeddings.shape[1]),
        "missing_chunk_ids": missing_ids,
        "stale_chunk_ids": stale_ids,
    }


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    first_result = upload_embeddings()
    second_result = upload_embeddings()
    print(
        json.dumps(
            {
                "first_upload": {
                    "uploaded": first_result["total_chunks_uploaded"],
                    "db_total": first_result["total_db_records"],
                    "stale_count": len(first_result["stale_chunk_ids"]),
                },
                "second_upload_idempotency_check": {
                    "uploaded": second_result["total_chunks_uploaded"],
                    "db_total": second_result["total_db_records"],
                    "duplicates_created": (
                        second_result["total_db_records"] - first_result["total_db_records"]
                    ),
                },
                "rls_enabled": second_result["table"]["rls_enabled"],
                "embedding_dimension": second_result["embedding_dimension"],
            },
            indent=2,
        )
    )
