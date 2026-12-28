"""
RAG Explanation Router for ScamShield.

Exposes secure, rate-limited, event-loop-safe FastAPI endpoints for:
  - POST /api/v1/rag/explain  (grounded threat explanations for ML/DL detections)
  - GET  /api/v1/rag/health   (lightweight health probe; never makes paid Gemini calls)
  - GET  /api/v1/rag/status   (admin-only detailed pgvector knowledge base status)
"""

import asyncio
from collections import defaultdict
import logging
import time
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import get_db
from app.models import Detection, User
from app.services.auth_service import get_current_admin_user, get_optional_current_user
from app.services.dl_detector import detect_email_dl
from app.services.rag.rag_chain import generate_threat_explanation
from app.services.rag.rag_schemas import ThreatExplanationResponse
from app.services.rag.vector_store import (
    EXPECTED_DIMENSION,
    FULL_TABLE_NAME,
    get_document_count,
    validate_vector_table,
    verify_database_connection,
)
from app.services.unified_detector import detect_unified

logger = logging.getLogger("scamshield.rag_router")

router = APIRouter(prefix="/api/v1/rag", tags=["RAG Explanations"])

# Input & execution safeguards
MAX_CONTENT_LENGTH = 10_000
EXPLAIN_TIMEOUT_SECONDS = 45.0
MAX_CONCURRENT_EXPLANATIONS = 4
_EXPLAIN_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_EXPLANATIONS)

# Rate limiting buckets (per-minute sliding window)
_RATE_WINDOW_SECONDS = 60
_GUEST_RATE_LIMIT = 5
_AUTH_RATE_LIMIT = 20
_RAG_RATE_BUCKET: Dict[str, List[float]] = defaultdict(list)


class RagExplainRequest(BaseModel):
    """
    Request schema for generating a grounded RAG threat explanation.

    Provide either:
    - `content` and `content_type` (runs the authoritative ML/DL detector without
      creating duplicate scan history records), OR
    - `scan_id` (authenticated users only; loads the verified scan owned by the user).

    Frontend-supplied predictions are intentionally not accepted.
    """

    content: Optional[str] = Field(
        default=None,
        description="Raw email, SMS, or URL content to analyze and explain (max 10,000 chars).",
    )
    content_type: Optional[Literal["email", "sms", "url"]] = Field(
        default=None,
        description="Content channel: 'email', 'sms', or 'url'.",
    )
    detection_method: Literal["ml", "dl"] = Field(
        default="ml",
        description="Detection method to run when `scan_id` is not provided: 'ml' or 'dl' (email only).",
    )
    scan_id: Optional[int] = Field(
        default=None,
        gt=0,
        description="Optional ID of an existing scan record owned by the authenticated user.",
    )

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Content must be a valid string.")
        stripped = value.strip()
        if not stripped:
            raise ValueError("Content must not be empty or consist solely of whitespace.")
        if len(stripped) > MAX_CONTENT_LENGTH:
            raise ValueError(f"Content exceeds maximum allowed length of {MAX_CONTENT_LENGTH} characters.")
        return stripped

    @model_validator(mode="after")
    def validate_source_fields(self) -> "RagExplainRequest":
        if self.scan_id is None:
            if not self.content or not self.content_type:
                raise ValueError(
                    "Provide either 'scan_id' (authenticated) or both 'content' and 'content_type'."
                )
        return self

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "content": "URGENT: Your bank account will be locked in 24 hours. Verify at http://fake-bank-kyc.example/login",
                    "content_type": "email",
                    "detection_method": "ml",
                },
                {
                    "content": "Your KYC expired. Click http://bit.ly/fakekyc to avoid account suspension.",
                    "content_type": "sms",
                    "detection_method": "ml",
                },
                {
                    "content": "http://paypal-security-verification.example/login",
                    "content_type": "url",
                    "detection_method": "ml",
                },
                {
                    "scan_id": 42,
                },
            ]
        }
    )


class RagHealthResponse(BaseModel):
    """Lightweight RAG service health status (zero Gemini API cost)."""

    status: Literal["ok", "degraded"]
    gemini_configured: bool
    gemini_model: str
    rag_db_configured: bool
    rag_db_connected: bool
    pgvector_enabled: bool


class RagStatusResponse(BaseModel):
    """Detailed knowledge base status restricted to administrators."""

    status: Literal["ok", "degraded"]
    table: str
    embedding_dimension: int
    total_documents: int
    rls_enabled: bool
    rls_forced: bool
    pgvector_version: Optional[str] = None
    gemini_configured: bool
    gemini_model: str
    guest_rate_limit_per_min: int
    auth_rate_limit_per_min: int


def _check_rag_rate_limit(request: Request, current_user: Optional[User]) -> None:
    """Enforces stricter per-minute limits for guest users than authenticated users."""
    now = time.time()
    if current_user is not None:
        bucket_key = f"user:{current_user.id}"
        limit = _AUTH_RATE_LIMIT
    else:
        client_ip = request.client.host if request.client else "unknown"
        bucket_key = f"guest:{client_ip}"
        limit = _GUEST_RATE_LIMIT

    timestamps = [t for t in _RAG_RATE_BUCKET[bucket_key] if now - t < _RATE_WINDOW_SECONDS]
    if len(timestamps) >= limit:
        logger.warning("RAG rate limit exceeded for %s (limit=%d/%ds).", bucket_key, limit, _RATE_WINDOW_SECONDS)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many explanation requests. Please wait a moment and try again.",
        )
    timestamps.append(now)
    _RAG_RATE_BUCKET[bucket_key] = timestamps


def _resolve_confidence(result: Dict[str, Any]) -> Optional[float]:
    """Extracts a normalized [0, 1] confidence/risk score from detector output."""
    risk = result.get("risk_percentage")
    if isinstance(risk, (int, float)):
        return round(max(0.0, min(1.0, float(risk) / 100.0)), 4)
    score = result.get("score")
    if isinstance(score, (int, float)) and 0.0 <= float(score) <= 1.0:
        return round(float(score), 4)
    return None


@router.get(
    "/health",
    response_model=RagHealthResponse,
    summary="RAG subsystem health check (no Gemini API call)",
)
async def rag_health_check() -> RagHealthResponse:
    """
    Lightweight health endpoint for monitoring the RAG subsystem.

    - Checks whether `GOOGLE_API_KEY` and `RAG_DATABASE_URL` are configured.
    - Verifies PostgreSQL `pgvector` connectivity if configured.
    - **Never invokes Gemini generation APIs**, so it incurs zero token cost.
    """
    rag_db_connected = False
    pgvector_enabled = False

    if settings.is_rag_db_configured:
        try:
            conn_info = await run_in_threadpool(verify_database_connection)
            rag_db_connected = bool(conn_info.get("connected"))
            pgvector_enabled = bool(conn_info.get("pgvector_enabled"))
        except Exception:
            logger.warning("RAG health check: pgvector database unreachable.")

    healthy = settings.is_gemini_configured and (
        not settings.is_rag_db_configured or (rag_db_connected and pgvector_enabled)
    )
    if not settings.is_rag_db_configured:
        healthy = False

    return RagHealthResponse(
        status="ok" if healthy else "degraded",
        gemini_configured=settings.is_gemini_configured,
        gemini_model=settings.gemini_model,
        rag_db_configured=settings.is_rag_db_configured,
        rag_db_connected=rag_db_connected,
        pgvector_enabled=pgvector_enabled,
    )


@router.get(
    "/status",
    response_model=RagStatusResponse,
    summary="Detailed RAG knowledge base status (Admin only)",
)
async def rag_status(
    current_admin: User = Depends(get_current_admin_user),
) -> RagStatusResponse:
    """
    Returns detailed knowledge base and pgvector metadata for administrators.
    Protected by the existing `get_current_admin_user` dependency (`role == 'ADMIN'`).
    """
    if not settings.is_rag_db_configured:
        return RagStatusResponse(
            status="degraded",
            table=FULL_TABLE_NAME,
            embedding_dimension=EXPECTED_DIMENSION,
            total_documents=0,
            rls_enabled=False,
            rls_forced=False,
            pgvector_version=None,
            gemini_configured=settings.is_gemini_configured,
            gemini_model=settings.gemini_model,
            guest_rate_limit_per_min=_GUEST_RATE_LIMIT,
            auth_rate_limit_per_min=_AUTH_RATE_LIMIT,
        )

    try:
        conn_info = await run_in_threadpool(verify_database_connection)
        table_info = await run_in_threadpool(validate_vector_table)
        total_docs = await run_in_threadpool(get_document_count)
    except Exception:
        logger.warning("Admin RAG status check failed for admin_id=%s.", current_admin.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="RAG vector database is currently unavailable.",
        ) from None

    return RagStatusResponse(
        status="ok" if conn_info.get("connected") and table_info.get("rls_enabled") else "degraded",
        table=table_info["table"],
        embedding_dimension=EXPECTED_DIMENSION,
        total_documents=total_docs,
        rls_enabled=bool(table_info["rls_enabled"]),
        rls_forced=bool(table_info["rls_forced"]),
        pgvector_version=conn_info.get("pgvector_version"),
        gemini_configured=settings.is_gemini_configured,
        gemini_model=settings.gemini_model,
        guest_rate_limit_per_min=_GUEST_RATE_LIMIT,
        auth_rate_limit_per_min=_AUTH_RATE_LIMIT,
    )


@router.post(
    "/explain",
    response_model=ThreatExplanationResponse,
    summary="Generate grounded RAG explanation for an email, SMS, URL, or stored scan",
    responses={
        200: {"description": "Grounded explanation (or graceful fallback preserving ML/DL result)."},
        400: {"description": "Invalid request parameters or unsupported channel for DL model."},
        401: {"description": "Authentication required to access a stored scan by scan_id."},
        404: {"description": "Scan record not found or not owned by the current user."},
        429: {"description": "Rate limit exceeded (stricter limit for guests)."},
        503: {"description": "Detection backend unavailable or DL disabled in this environment."},
        504: {"description": "Explanation request timed out."},
    },
)
async def explain_threat(
    request: Request,
    payload: RagExplainRequest = Body(...),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> ThreatExplanationResponse:
    """
    Generates a grounded, citation-verified explanation for a scam/phishing verdict.

    - **Authoritative Verdict**: Always derived server-side from the existing ML/DL
      detector or an authenticated user's own stored scan record (`scan_id`).
    - **No Duplicate History**: Running an explanation does **not** insert new rows
      into the `detections` history table.
    - **Event-Loop Safe**: Executes ML/DL, Sentence Transformers, pgvector, and Gemini
      calls in a worker thread pool with bounded concurrency and timeout.
    - **Resilient**: Gemini or retrieval failures degrade gracefully (`success: false`)
      while keeping the authoritative ML/DL prediction unchanged.
    """
    _check_rag_rate_limit(request, current_user)

    # 1. Obtain authoritative content + detection verdict
    if payload.scan_id is not None:
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication is required to explain a stored scan.",
            )

        record = (
            db.query(Detection)
            .filter(Detection.id == payload.scan_id, Detection.user_id == current_user.id)
            .first()
        )
        if not record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Scan record not found or unauthorized.",
            )

        content_text = record.input_text
        content_type = record.input_type.lower()
        detection_label = record.classification
        confidence_score = (
            round(max(0.0, min(1.0, float(record.risk_percentage) / 100.0)), 4)
            if record.risk_percentage is not None
            else None
        )
    else:
        content_text = payload.content or ""
        content_type = (payload.content_type or "").lower()

        if payload.detection_method == "dl":
            if settings.disable_dl:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Deep Learning detection is unavailable in the production deployment.",
                )
            if content_type != "email":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Deep Learning Bi-LSTM model only supports content_type='email'.",
                )
            try:
                det_result = await run_in_threadpool(detect_email_dl, content_text)
            except Exception:
                logger.error("RAG explain DL inference failure.")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Detection service temporarily unavailable.",
                ) from None
        else:
            try:
                det_result = await run_in_threadpool(detect_unified, content_text, content_type)
            except ValueError as val_err:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(val_err),
                ) from None
            except Exception:
                logger.error("RAG explain ML inference failure for type=%s.", content_type)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Detection service temporarily unavailable.",
                ) from None

        detection_label = str(det_result.get("classification") or "unknown")
        confidence_score = _resolve_confidence(det_result)

    # 2. Generate grounded RAG explanation inside bounded semaphore + timeout
    try:
        async with _EXPLAIN_SEMAPHORE:
            explanation = await asyncio.wait_for(
                run_in_threadpool(
                    generate_threat_explanation,
                    content=content_text,
                    content_type=content_type,
                    detection_label=detection_label,
                    confidence_score=confidence_score,
                ),
                timeout=EXPLAIN_TIMEOUT_SECONDS,
            )
    except asyncio.TimeoutError:
        logger.warning("RAG explain timed out after %.1fs for type=%s.", EXPLAIN_TIMEOUT_SECONDS, content_type)
        return ThreatExplanationResponse(
            success=False,
            content_type=content_type,
            detection_label=detection_label,
            confidence_score=confidence_score,
            explanation=(
                f"AI explanation timed out. The existing ML/DL detection result "
                f"({detection_label}) remains unchanged."
            ),
            suspicious_indicators=[],
            recommended_actions=[
                "Treat unexpected urgent messages, links, or payment requests with caution.",
                "Verify requests independently using an official website, app, or phone number.",
                "Never share passwords, OTPs, or banking PINs.",
            ],
            citations=[],
            cited_chunk_ids=[],
            invalid_citations_dropped=[],
            grounding_status="unavailable",
            retrieved_count=0,
            model_used=settings.gemini_model if settings.is_gemini_configured else None,
            error="TimeoutError: Explanation request timed out.",
        )

    logger.info(
        "RAG explain served | user=%s | type=%s | success=%s | grounding=%s | citations=%d",
        current_user.id if current_user else "guest",
        content_type,
        explanation.success,
        explanation.grounding_status,
        len(explanation.citations),
    )
    return explanation
