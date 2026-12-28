/**
 * TypeScript interfaces matching ScamShield backend OpenAPI schema for RAG endpoints.
 * Source: backend/app/routers/rag.py & backend/app/services/rag/rag_schemas.py
 */

export type GroundingStatus =
  | 'grounded'
  | 'partial'
  | 'insufficient_context'
  | 'unavailable';

export interface RagExplainRequest {
  content?: string | null;
  content_type?: 'email' | 'sms' | 'url' | null;
  detection_method?: 'ml' | 'dl';
  scan_id?: number | null;
}

export interface SourceCitation {
  chunk_id: string;
  source: string;
  source_url?: string | null;
  page_number?: number | null;
  similarity_score: number;
}

export interface ThreatExplanationResponse {
  success: boolean;
  content_type: string;
  detection_label: string;
  confidence_score?: number | null;
  explanation: string;
  suspicious_indicators: string[];
  recommended_actions: string[];
  citations: SourceCitation[];
  cited_chunk_ids: string[];
  invalid_citations_dropped: string[];
  grounding_status: GroundingStatus;
  retrieved_count: number;
  model_used?: string | null;
  error?: string | null;
}
