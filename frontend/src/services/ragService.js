/**
 * RAG Explanation API Service for ScamShield.
 * Reuses the centralized Axios instance (`api.js`) so base URL resolution,
 * HTTP-only JWT cookies (`withCredentials: true`), and Bearer headers stay consistent.
 */

import api from './api.js';

/**
 * Trusted official HTTPS hosts allowed for clickable source citation links.
 * User-submitted URLs and unverified hosts are never rendered as clickable links.
 */
export const TRUSTED_CITATION_HOSTS = new Set([
  'www.cert-in.org.in',
  'cert-in.org.in',
  'www.rbi.org.in',
]);

/**
 * Validates that a citation URL uses HTTPS and belongs to the trusted allowlist.
 * @param {string | null | undefined} url
 * @returns {boolean}
 */
export function isTrustedCitationUrl(url) {
  if (!url || typeof url !== 'string') return false;
  try {
    const parsed = new URL(url.trim());
    return parsed.protocol === 'https:' && TRUSTED_CITATION_HOSTS.has(parsed.hostname.toLowerCase());
  } catch {
    return false;
  }
}

/**
 * Calls POST /api/v1/rag/explain to generate a grounded Gemini explanation.
 *
 * Security notes:
 * - Never sends frontend-generated detection labels or confidence scores.
 * - Uses `scan_id` when authenticated and available; otherwise submits raw content.
 * - Supports request cancellation via `AbortSignal`.
 * - Does not persist scanned content or explanations to localStorage.
 *
 * @param {import('../types/rag').RagExplainRequest} payload
 * @param {{ signal?: AbortSignal, timeout?: number }} [options]
 * @returns {Promise<import('../types/rag').ThreatExplanationResponse>}
 */
export async function explainThreat(payload, options = {}) {
  const body = {};

  if (payload?.scan_id && Number.isInteger(payload.scan_id) && payload.scan_id > 0) {
    body.scan_id = payload.scan_id;
  } else {
    body.content = payload?.content;
    body.content_type = payload?.content_type;
    body.detection_method = payload?.detection_method === 'dl' ? 'dl' : 'ml';
  }

  const response = await api.post('/rag/explain', body, {
    withCredentials: true,
    signal: options.signal,
    timeout: options.timeout ?? 50000,
  });

  return response.data;
}

/**
 * Maps an Axios/network error from /rag/explain into a safe, user-friendly state.
 * Never exposes internal server tracebacks, API keys, or DB connection strings.
 *
 * @param {any} err
 * @returns {{ code: string, message: string, retryAfterSeconds: number | null }}
 */
export function classifyRagError(err) {
  if (err?.code === 'ERR_CANCELED' || err?.name === 'CanceledError' || err?.name === 'AbortError') {
    return { code: 'canceled', message: '', retryAfterSeconds: null };
  }

  const status = err?.response?.status;
  const retryAfterRaw = err?.response?.headers?.['retry-after'];
  const retryAfterSeconds =
    retryAfterRaw && !Number.isNaN(Number(retryAfterRaw)) ? Math.max(1, Math.ceil(Number(retryAfterRaw))) : null;

  if (err?.code === 'ECONNABORTED' || err?.message?.toLowerCase().includes('timeout')) {
    return {
      code: 'timeout',
      message: 'The AI explanation request timed out. Your detection verdict above remains valid.',
      retryAfterSeconds: null,
    };
  }

  if (!err?.response) {
    return {
      code: 'network',
      message: 'Unable to reach the explanation service. Please check your connection and try again.',
      retryAfterSeconds: null,
    };
  }

  if (status === 429) {
    return {
      code: 'rate_limited',
      message: retryAfterSeconds
        ? `Too many explanation requests. Please wait ${retryAfterSeconds}s and try again.`
        : 'Too many explanation requests. Please wait a minute before requesting another explanation.',
      retryAfterSeconds,
    };
  }

  if (status === 401) {
    return {
      code: 'unauthorized',
      message: 'Please sign in to request an AI explanation for a saved scan record.',
      retryAfterSeconds: null,
    };
  }

  if (status === 404) {
    return {
      code: 'not_found',
      message: 'That saved scan could not be found or is not accessible from this account.',
      retryAfterSeconds: null,
    };
  }

  if (status === 503) {
    return {
      code: 'unavailable',
      message: 'The AI explanation service is temporarily unavailable. Your scan verdict remains valid.',
      retryAfterSeconds: null,
    };
  }

  if (status === 504) {
    return {
      code: 'timeout',
      message: 'The AI explanation timed out on the server. Your scan verdict remains valid.',
      retryAfterSeconds: null,
    };
  }

  return {
    code: 'error',
    message: 'Unable to generate an AI explanation right now. Your detection verdict remains valid.',
    retryAfterSeconds: null,
  };
}
