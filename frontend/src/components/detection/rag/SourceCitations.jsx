import React from 'react';
import { BookOpen, ExternalLink } from 'lucide-react';
import { isTrustedCitationUrl } from '../../../services/ragService';

/**
 * Renders verified server-side source citations.
 * Official URLs are only made clickable if they pass HTTPS + trusted host allowlist validation.
 */
export default function SourceCitations({ citations = [] }) {
  if (!Array.isArray(citations) || citations.length === 0) {
    return null;
  }

  return (
    <div className="space-y-2 pt-1">
      <div className="flex items-center gap-1.5">
        <BookOpen className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400 shrink-0" />
        <h5 className="text-[11px] font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400">
          Verified Official Sources ({citations.length})
        </h5>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
        {citations.map((citation) => {
          const trusted = isTrustedCitationUrl(citation.source_url);
          const pageLabel =
            typeof citation.page_number === 'number' ? `Page ${citation.page_number}` : 'Page N/A';

          return (
            <div
              key={citation.chunk_id}
              className="flex items-center justify-between gap-2.5 px-3.5 py-2.5 rounded-xl bg-slate-50/90 dark:bg-[#070b13] border border-slate-200/80 dark:border-slate-800/90 hover:border-blue-500/40 transition-colors text-xs"
            >
              <div className="min-w-0">
                <div className="font-semibold text-slate-900 dark:text-slate-100 truncate">
                  {String(citation.source || 'Official Document')}
                </div>
                <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                  {pageLabel}
                  {typeof citation.similarity_score === 'number'
                    ? ` • ${(citation.similarity_score * 100).toFixed(0)}% match`
                    : ''}
                </div>
              </div>
              {trusted && (
                <a
                  href={citation.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-blue-50 dark:bg-blue-950/70 border border-blue-200/70 dark:border-blue-800/60 text-blue-700 dark:text-blue-300 font-semibold text-[11px] hover:bg-blue-100 dark:hover:bg-blue-900/60 transition-colors shrink-0"
                >
                  <span>PDF</span>
                  <ExternalLink className="w-3 h-3" />
                </a>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
