"""
Pydantic schemas for ScamShield's grounded Gemini RAG explanations.
"""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

GroundingStatus = Literal["grounded", "partial", "insufficient_context"]
ResponseGroundingStatus = Literal["grounded", "partial", "insufficient_context", "unavailable"]


class GeminiExplanationOutput(BaseModel):
    """Structured output returned directly by Gemini."""

    explanation: str = Field(
        ...,
        description=(
            "Clear, concise explanation of why the existing ML/DL detector produced "
            "this classification, grounded in retrieved cybersecurity excerpts."
        ),
    )
    suspicious_indicators: List[str] = Field(
        default_factory=list,
        description=(
            "Specific indicators supported by the submitted content (empty list if "
            "no suspicious indicators are present)."
        ),
    )
    recommended_actions: List[str] = Field(
        default_factory=list,
        description="Practical, safe next steps for the user.",
    )
    cited_chunk_ids: List[str] = Field(
        default_factory=list,
        description=(
            "Exact chunk_id values from the retrieved reference excerpts that support "
            "the explanation. Never invent or modify chunk IDs."
        ),
    )
    grounding_status: GroundingStatus = Field(
        default="insufficient_context",
        description=(
            "'grounded' if directly supported by retrieved excerpts, 'partial' if only "
            "partially supported, or 'insufficient_context' if no relevant excerpts support it."
        ),
    )


class SourceCitation(BaseModel):
    """Verified citation built server-side from actual retrieved database rows."""

    chunk_id: str
    source: str
    source_url: Optional[str] = None
    page_number: Optional[int] = None
    similarity_score: float


class ThreatExplanationResponse(BaseModel):
    """
    Final server-assembled RAG explanation response.

    The original ML/DL `detection_label` and `confidence_score` are always
    attached server-side and never generated or overridden by Gemini.
    """

    success: bool = True
    content_type: str
    detection_label: str
    confidence_score: Optional[float] = None
    explanation: str
    suspicious_indicators: List[str] = Field(default_factory=list)
    recommended_actions: List[str] = Field(default_factory=list)
    citations: List[SourceCitation] = Field(default_factory=list)
    cited_chunk_ids: List[str] = Field(default_factory=list)
    invalid_citations_dropped: List[str] = Field(default_factory=list)
    grounding_status: ResponseGroundingStatus = "insufficient_context"
    retrieved_count: int = 0
    model_used: Optional[str] = None
    error: Optional[str] = None
