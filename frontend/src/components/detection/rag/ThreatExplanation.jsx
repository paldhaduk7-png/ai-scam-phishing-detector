import React, { useEffect, useRef, useState } from 'react';
import {
  Sparkles,
  AlertCircle,
  Info,
  RotateCcw,
  ShieldAlert,
  Clock,
  Lock,
} from 'lucide-react';
import Button from '../../common/Button';
import ExplanationSkeleton from './ExplanationSkeleton';
import SuspiciousIndicators from './SuspiciousIndicators';
import SafetyRecommendations from './SafetyRecommendations';
import SourceCitations from './SourceCitations';
import { classifyRagError, explainThreat } from '../../../services/ragService';

const GROUNDING_BADGE_MAP = {
  grounded: {
    label: 'Grounded in Official Docs',
    className:
      'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800/60',
  },
  partial: {
    label: 'Partially Grounded',
    className:
      'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800/60',
  },
  insufficient_context: {
    label: 'Limited Reference Context',
    className:
      'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
  },
  unavailable: {
    label: 'AI Unavailable',
    className:
      'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800/60',
  },
};

/**
 * On-demand Gemini RAG explanation panel rendered beneath DetectionResult.
 *
 * - Never auto-invokes Gemini; waits for explicit user click.
 * - Cancels any in-flight request on unmount (remount via `key={scanKey}` resets cleanly).
 * - Renders all model output strictly as plain text (never dangerouslySetInnerHTML).
 * - Preserves the original ML/DL verdict and never overwrites it.
 */
export default function ThreatExplanation({ scanContext }) {
  const [status, setStatus] = useState('idle'); // 'idle' | 'loading' | 'success' | 'error'
  const [data, setData] = useState(null);
  const [errorInfo, setErrorInfo] = useState(null);

  const abortRef = useRef(null);
  const requestIdRef = useRef(0);

  // Abort any in-flight request on unmount (switching scans or resetting)
  useEffect(() => {
    const idRef = requestIdRef;
    return () => {
      idRef.current += 1;
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
    };
  }, []);

  const canExplain = Boolean(
    scanContext &&
      ((Number.isInteger(scanContext.scan_id) && scanContext.scan_id > 0) ||
        (scanContext.content && scanContext.content_type))
  );

  if (!canExplain) {
    return null;
  }

  const handleGenerate = async () => {
    if (status === 'loading') return;

    const myRequestId = ++requestIdRef.current;
    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;

    setStatus('loading');
    setData(null);
    setErrorInfo(null);

    try {
      const response = await explainThreat(scanContext, { signal: controller.signal });

      // Ignore stale responses if the user switched scans or reset
      if (myRequestId !== requestIdRef.current) return;

      setData(response);
      setStatus('success');
    } catch (err) {
      if (myRequestId !== requestIdRef.current) return;
      const classified = classifyRagError(err);
      if (classified.code === 'canceled') return;
      setErrorInfo(classified);
      setStatus('error');
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
    }
  };

  return (
    <div className="space-y-3 text-left">
      {/* Initial Action Row (never auto-runs) */}
      {status === 'idle' && (
        <div className="p-4 rounded-2xl border border-blue-200/70 dark:border-blue-900/50 bg-gradient-to-r from-blue-50/70 to-indigo-50/40 dark:from-blue-950/30 dark:to-indigo-950/20 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-blue-600/10 dark:bg-blue-500/20 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
              <Sparkles className="w-4 h-4" />
            </div>
            <div>
              <h4 className="text-xs sm:text-sm font-bold text-slate-900 dark:text-white">
                Want to understand why?
              </h4>
              <p className="text-[11px] text-slate-600 dark:text-slate-400 mt-0.5 leading-snug">
                Generate a Gemini AI explanation grounded in official CERT-In &amp; RBI cybersecurity guides.
              </p>
            </div>
          </div>

          <Button
            type="button"
            variant="primary"
            size="sm"
            onClick={handleGenerate}
            disabled={status === 'loading'}
            icon={Sparkles}
            className="rounded-xl text-xs font-semibold px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white shrink-0"
          >
            Generate AI Explanation
          </Button>
        </div>
      )}

      {/* Loading State */}
      {status === 'loading' && <ExplanationSkeleton />}

      {/* Error State (HTTP 429, 401, timeout, network, unavailable) */}
      {status === 'error' && errorInfo && (
        <div
          className="p-4 rounded-2xl border border-amber-200 dark:border-amber-900/50 bg-amber-50/70 dark:bg-amber-950/25 space-y-2.5"
          role="alert"
        >
          <div className="flex items-start gap-2.5">
            {errorInfo.code === 'rate_limited' ? (
              <Clock className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            ) : errorInfo.code === 'unauthorized' ? (
              <Lock className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            ) : (
              <AlertCircle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            )}
            <div className="flex-1 space-y-1">
              <p className="text-xs font-bold text-amber-950 dark:text-amber-200">
                AI Explanation Unavailable
              </p>
              <p className="text-xs text-amber-900/90 dark:text-amber-300/90 leading-snug">
                {errorInfo.message}
              </p>
            </div>
          </div>
          {errorInfo.code !== 'unauthorized' && (
            <div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleGenerate}
                icon={RotateCcw}
                className="rounded-xl text-xs bg-white/90 dark:bg-slate-900/90 border-amber-300 dark:border-amber-800"
              >
                Try Again
              </Button>
            </div>
          )}
        </div>
      )}

      {/* Success / Graceful Fallback Response */}
      {status === 'success' && data && (
        <div className="p-5 sm:p-6 rounded-2xl border border-blue-200/70 dark:border-slate-800 bg-white dark:bg-[#0b111e] space-y-5 shadow-sm animate-fadeIn">
          {/* Header */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3.5 border-b border-slate-200/70 dark:border-slate-800/90">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-blue-600/10 dark:bg-blue-500/15 border border-blue-500/20 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
                {data.success ? (
                  <Sparkles className="w-5 h-5" />
                ) : (
                  <ShieldAlert className="w-5 h-5 text-amber-600 dark:text-amber-400" />
                )}
              </div>
              <div>
                <h4 className="text-base font-bold text-slate-900 dark:text-white tracking-tight">
                  AI Threat Explanation
                </h4>
                {data.model_used && (
                  <p className="text-[11px] font-mono text-slate-500 dark:text-slate-400">
                    Powered by {String(data.model_used)} • Grounded RAG Analysis
                  </p>
                )}
              </div>
            </div>

            {(() => {
              const badge =
                GROUNDING_BADGE_MAP[data.grounding_status] || GROUNDING_BADGE_MAP.insufficient_context;
              return (
                <span
                  className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-bold border self-start sm:self-auto ${badge.className}`}
                >
                  {data.grounding_status === 'grounded' && (
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                  )}
                  {badge.label}
                </span>
              );
            })()}
          </div>

          {/* Insufficient Context / Fallback Notice */}
          {data.grounding_status === 'insufficient_context' && (
            <div className="flex items-start gap-2 p-3 rounded-xl bg-slate-50 dark:bg-slate-900/70 border border-slate-200 dark:border-slate-800 text-xs text-slate-600 dark:text-slate-400">
              <Info className="w-4 h-4 shrink-0 mt-0.5 text-slate-500" />
              <span>
                No closely matching CERT-In or RBI excerpts were found for this input, so this explanation provides general guidance without citations.
              </span>
            </div>
          )}

          {!data.success && (
            <div className="flex items-start gap-2 p-3 rounded-xl bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900/40 text-xs text-amber-900 dark:text-amber-300">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>
                Gemini is temporarily unavailable. Your original detection verdict above remains unchanged.
              </span>
            </div>
          )}

          {/* Plain-text Explanation Body (never dangerouslySetInnerHTML) */}
          <div className="p-4 rounded-xl bg-slate-50/80 dark:bg-[#070b13] border border-slate-200/70 dark:border-slate-800/80">
            <p className="text-sm text-slate-800 dark:text-slate-200 leading-relaxed whitespace-pre-wrap break-words">
              {String(data.explanation || '')}
            </p>
          </div>

          {/* Indicators & Safety Recommendations */}
          {(data.suspicious_indicators?.length > 0 || data.recommended_actions?.length > 0) && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <SuspiciousIndicators indicators={data.suspicious_indicators} />
              <SafetyRecommendations actions={data.recommended_actions} />
            </div>
          )}

          {/* Verified Official Source Citations */}
          <SourceCitations citations={data.citations} />

          {/* External AI Disclosure */}
          <p className="pt-3 border-t border-slate-100 dark:border-slate-800/80 text-[11px] text-slate-400 dark:text-slate-500 leading-snug">
            Generated on demand by Google Gemini using official cybersecurity references. Submitted content is redacted for sensitive secrets (passwords, OTPs, tokens) before external processing. Never click suspicious links found in scanned messages.
          </p>
        </div>
      )}
    </div>
  );
}
