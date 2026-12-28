"""
Grounded Gemini RAG Chain for ScamShield.

Uses LangChain LCEL to combine:
  1. Sensitive-data redaction on user-submitted content
  2. Semantic retrieval from Supabase pgvector (`retriever.retrieve_documents`)
  3. Secure prompt formatting (`prompts.get_rag_prompt`)
  4. Gemini structured output (`ChatGoogleGenerativeAI.with_structured_output`)
  5. Server-side citation verification & preservation of original ML/DL predictions
"""

import logging
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from langchain_core.runnables import Runnable, RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import settings
from app.services.rag.prompts import get_rag_prompt
from app.services.rag.rag_schemas import (
    GeminiExplanationOutput,
    SourceCitation,
    ThreatExplanationResponse,
)
from app.services.rag.retriever import (
    DEFAULT_MIN_SIMILARITY,
    DEFAULT_TOP_K,
    format_retrieved_context,
    retrieve_documents,
)

logger = logging.getLogger("scamshield.rag.chain")

SUPPORTED_CONTENT_TYPES = {"email", "sms", "url"}
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_MAX_OUTPUT_TOKENS = 1024
DEFAULT_REQUEST_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 2
MAX_CONTENT_CHARS = 4000

# Patterns to redact sensitive secrets before sending content to Gemini
_REDACTION_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    # Bearer / JWT / API keys
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "[REDACTED_API_KEY]"),
    # Password / PIN / CVV / token / secret key-value assignments
    (
        re.compile(r"(?i)\b(password|passwd|pwd|passcode|pin|cvv|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*\S+"),
        r"\1: [REDACTED]",
    ),
    # OTP / verification codes (e.g., "OTP is 123456", "verification code: 9876")
    (
        re.compile(r"(?i)\b(otp|one[- ]time password|verification code|security code)\s*(?:is|:|=|-)?\s*\d{4,8}\b"),
        r"\1: [REDACTED_OTP]",
    ),
    # Credit/debit card-like 13-19 digit sequences
    (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[REDACTED_NUMBER]"),
    # Email addresses (keep domain for phishing analysis while redacting local-part)
    (
        re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"),
        r"[REDACTED_USER]@\2",
    ),
    # Long phone numbers (10-13 digits)
    (re.compile(r"(?<!\w)(?:\+?\d[\s\-]?){10,13}(?!\w)"), "[REDACTED_PHONE]"),
]


def redact_sensitive_info(text: str, max_chars: int = MAX_CONTENT_CHARS) -> str:
    """Redacts passwords, OTPs, tokens, card numbers, emails, and phone numbers."""
    if not text:
        return ""
    sanitized = text
    for pattern, replacement in _REDACTION_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    sanitized = sanitized.strip()
    if len(sanitized) > max_chars:
        sanitized = sanitized[:max_chars] + "\n...[truncated]"
    return sanitized


def _sanitize_error(exc: Exception) -> str:
    """Produces a safe error summary without leaking API keys, URLs, or credentials."""
    exc_name = type(exc).__name__
    msg = str(exc).lower()
    if "429" in msg or "rate limit" in msg or "quota" in msg or "resource_exhausted" in msg:
        return f"{exc_name}: Gemini API rate limit or quota exceeded."
    if "timeout" in msg or "timed out" in msg or "deadline" in msg:
        return f"{exc_name}: Gemini API request timed out."
    if "404" in msg or "not found" in msg or "unsupported" in msg:
        return f"{exc_name}: Configured Gemini model is unavailable or unsupported."
    if "401" in msg or "403" in msg or "api key" in msg or "permission" in msg or "unauthenticated" in msg:
        return f"{exc_name}: Gemini API authentication or permission error."
    if "connect" in msg or "network" in msg or "getaddrinfo" in msg:
        return f"{exc_name}: Network error while reaching Gemini API."
    return f"{exc_name}: Unable to generate threat explanation."


def _normalize_content_type(content_type: str) -> str:
    normalized = (content_type or "").strip().lower()
    if normalized not in SUPPORTED_CONTENT_TYPES:
        raise ValueError(
            f"Unsupported content_type {content_type!r}. Must be one of {sorted(SUPPORTED_CONTENT_TYPES)}."
        )
    return normalized


def build_retrieval_query(
    sanitized_content: str,
    content_type: str,
    detection_label: str,
) -> str:
    """Builds a concise retrieval query from content type, detection label, and sanitized text."""
    snippet = " ".join(sanitized_content.split())[:300]
    return f"{content_type} {detection_label} scam phishing safety guidance: {snippet}".strip()


def validate_and_build_citations(
    cited_chunk_ids: List[str],
    retrieved_docs: List[Dict[str, Any]],
) -> Tuple[List[SourceCitation], List[str], List[str]]:
    """
    Validates LLM-cited chunk IDs against actual retrieved documents.

    Returns:
        Tuple of `(verified_citations, valid_chunk_ids, invalid_chunk_ids_dropped)`.
    """
    docs_by_id: Dict[str, Dict[str, Any]] = {
        str(doc["chunk_id"]): doc for doc in retrieved_docs if doc.get("chunk_id")
    }

    verified_citations: List[SourceCitation] = []
    valid_ids: List[str] = []
    invalid_ids: List[str] = []
    seen_valid: set[str] = set()

    for raw_id in cited_chunk_ids or []:
        cid = str(raw_id).strip()
        if not cid:
            continue
        if cid in docs_by_id:
            if cid not in seen_valid:
                seen_valid.add(cid)
                doc = docs_by_id[cid]
                valid_ids.append(cid)
                verified_citations.append(
                    SourceCitation(
                        chunk_id=cid,
                        source=str(doc.get("source", "unknown")),
                        source_url=doc.get("source_url"),
                        page_number=doc.get("page_number"),
                        similarity_score=float(doc.get("similarity_score", 0.0)),
                    )
                )
        else:
            invalid_ids.append(cid)

    if invalid_ids:
        logger.warning(
            "Dropped %d invalid/fabricated citation ID(s) returned by Gemini.",
            len(invalid_ids),
        )

    return verified_citations, valid_ids, invalid_ids


def get_gemini_model(
    model_name: Optional[str] = None,
    api_key: Optional[str] = None,
    temperature: float = 0.1,
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    timeout: float = DEFAULT_REQUEST_TIMEOUT,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> ChatGoogleGenerativeAI:
    """
    Instantiates a ChatGoogleGenerativeAI client using configured settings.

    Raises:
        ValueError: If GOOGLE_API_KEY is not configured.
    """
    resolved_key = api_key if api_key is not None else settings.google_api_key
    if not resolved_key:
        raise ValueError(
            "GOOGLE_API_KEY is not configured. Existing ML/DL detection still works without Gemini."
        )

    resolved_model = (model_name or settings.gemini_model or DEFAULT_GEMINI_MODEL).strip()
    logger.info("Initializing ChatGoogleGenerativeAI (model=%s, timeout=%.1fs, max_retries=%d).", resolved_model, timeout, max_retries)
    return ChatGoogleGenerativeAI(
        model=resolved_model,
        google_api_key=resolved_key,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        timeout=timeout,
        max_retries=max_retries,
    )


def build_rag_chain(
    llm: Optional[Any] = None,
    retriever_fn: Optional[Callable[..., List[Dict[str, Any]]]] = None,
    top_k: int = DEFAULT_TOP_K,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
) -> Runnable[Dict[str, Any], Dict[str, Any]]:
    """
    Builds a LangChain LCEL runnable pipeline:
      prepare & redact input -> retrieve context -> prompt -> Gemini structured output -> server-side validation
    """
    active_retriever = retriever_fn or retrieve_documents
    prompt = get_rag_prompt()
    active_llm = llm or get_gemini_model()
    structured_llm = active_llm.with_structured_output(GeminiExplanationOutput)
    generation_chain = prompt | structured_llm

    def _prepare_and_retrieve(payload: Dict[str, Any]) -> Dict[str, Any]:
        content_type = _normalize_content_type(str(payload.get("content_type", "")))
        detection_label = str(payload.get("detection_label", "")).strip() or "unknown"
        confidence_score = payload.get("confidence_score")
        raw_content = str(payload.get("content", ""))

        sanitized_content = redact_sensitive_info(raw_content)
        retrieval_query = build_retrieval_query(sanitized_content, content_type, detection_label)

        retrieved_docs: List[Dict[str, Any]] = []
        retrieval_error: Optional[str] = None
        if retrieval_query:
            try:
                retrieved_docs = active_retriever(
                    retrieval_query,
                    top_k=top_k,
                    min_similarity=min_similarity,
                )
            except Exception as exc:
                retrieval_error = _sanitize_error(exc)
                logger.warning("RAG retrieval failed; proceeding without retrieved context: %s", retrieval_error)

        confidence_display = (
            f"{float(confidence_score):.2%}" if isinstance(confidence_score, (int, float)) else "Not provided"
        )

        return {
            "content_type": content_type,
            "detection_label": detection_label,
            "confidence_score": float(confidence_score) if isinstance(confidence_score, (int, float)) else None,
            "confidence_score_display": confidence_display,
            "sanitized_content": sanitized_content,
            "retrieved_docs": retrieved_docs,
            "retrieved_context": format_retrieved_context(retrieved_docs),
            "retrieval_error": retrieval_error,
        }

    def _invoke_and_validate(ctx: Dict[str, Any]) -> Dict[str, Any]:
        raw_output = generation_chain.invoke(
            {
                "content_type": ctx["content_type"],
                "detection_label": ctx["detection_label"],
                "confidence_score_display": ctx["confidence_score_display"],
                "sanitized_content": ctx["sanitized_content"],
                "retrieved_context": ctx["retrieved_context"],
            }
        )

        if isinstance(raw_output, GeminiExplanationOutput):
            parsed = raw_output
        elif isinstance(raw_output, dict):
            parsed = GeminiExplanationOutput.model_validate(raw_output)
        else:
            raise ValueError(f"Unexpected structured output type: {type(raw_output).__name__}")

        citations, valid_ids, invalid_ids = validate_and_build_citations(
            parsed.cited_chunk_ids,
            ctx["retrieved_docs"],
        )

        # Enforce accurate server-side grounding status
        if not ctx["retrieved_docs"]:
            grounding_status = "insufficient_context"
        elif not valid_ids:
            grounding_status = "insufficient_context" if invalid_ids else "partial"
        else:
            grounding_status = parsed.grounding_status

        return {
            "content_type": ctx["content_type"],
            "detection_label": ctx["detection_label"],
            "confidence_score": ctx["confidence_score"],
            "explanation": parsed.explanation,
            "suspicious_indicators": list(parsed.suspicious_indicators),
            "recommended_actions": list(parsed.recommended_actions),
            "citations": citations,
            "cited_chunk_ids": valid_ids,
            "invalid_citations_dropped": invalid_ids,
            "grounding_status": grounding_status,
            "retrieved_count": len(ctx["retrieved_docs"]),
        }

    return RunnableLambda(_prepare_and_retrieve) | RunnableLambda(_invoke_and_validate)


def generate_threat_explanation(
    content: str,
    content_type: str,
    detection_label: str,
    confidence_score: Optional[float] = None,
    llm: Optional[Any] = None,
    retriever_fn: Optional[Callable[..., List[Dict[str, Any]]]] = None,
    top_k: int = DEFAULT_TOP_K,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
) -> ThreatExplanationResponse:
    """
    Generates a grounded, citation-verified explanation for an existing ML/DL prediction.

    Always preserves the original `detection_label` and `confidence_score` server-side.
    Never raises on Gemini or retrieval failures so existing ML/DL detection is unaffected.
    """
    normalized_type = _normalize_content_type(content_type)
    clean_label = str(detection_label or "").strip() or "unknown"
    preserved_score = float(confidence_score) if isinstance(confidence_score, (int, float)) else None
    model_name = getattr(llm, "model", None) or settings.gemini_model or DEFAULT_GEMINI_MODEL

    try:
        chain = build_rag_chain(
            llm=llm,
            retriever_fn=retriever_fn,
            top_k=top_k,
            min_similarity=min_similarity,
        )
        result = chain.invoke(
            {
                "content": content,
                "content_type": normalized_type,
                "detection_label": clean_label,
                "confidence_score": preserved_score,
            }
        )
        logger.info(
            "RAG explanation generated | type=%s | retrieved=%d | citations=%d | dropped=%d | grounding=%s",
            normalized_type,
            result["retrieved_count"],
            len(result["citations"]),
            len(result["invalid_citations_dropped"]),
            result["grounding_status"],
        )
        return ThreatExplanationResponse(
            success=True,
            content_type=normalized_type,
            detection_label=clean_label,
            confidence_score=preserved_score,
            explanation=result["explanation"],
            suspicious_indicators=result["suspicious_indicators"],
            recommended_actions=result["recommended_actions"],
            citations=result["citations"],
            cited_chunk_ids=result["cited_chunk_ids"],
            invalid_citations_dropped=result["invalid_citations_dropped"],
            grounding_status=result["grounding_status"],
            retrieved_count=result["retrieved_count"],
            model_used=str(model_name),
            error=None,
        )
    except Exception as exc:
        safe_err = _sanitize_error(exc)
        logger.warning("RAG explanation unavailable (%s); returning fallback preserving ML/DL result.", safe_err)
        return ThreatExplanationResponse(
            success=False,
            content_type=normalized_type,
            detection_label=clean_label,
            confidence_score=preserved_score,
            explanation=(
                f"AI explanation is temporarily unavailable. The existing ML/DL detection "
                f"result ({clean_label}) remains unchanged."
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
            model_used=str(model_name) if settings.is_gemini_configured or llm is not None else None,
            error=safe_err,
        )
