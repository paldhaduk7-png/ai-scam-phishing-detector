import React from 'react';
import { AlertTriangle } from 'lucide-react';

/**
 * Renders suspicious indicators returned by the RAG explanation as plain text.
 */
export default function SuspiciousIndicators({ indicators = [] }) {
  if (!Array.isArray(indicators) || indicators.length === 0) {
    return null;
  }

  return (
    <div className="p-3.5 rounded-xl bg-rose-50/60 dark:bg-rose-950/20 border border-rose-200/70 dark:border-rose-900/40 space-y-2">
      <div className="flex items-center gap-1.5">
        <AlertTriangle className="w-3.5 h-3.5 text-rose-600 dark:text-rose-400 shrink-0" />
        <h5 className="text-[11px] font-bold uppercase tracking-wider text-rose-800 dark:text-rose-300">
          Suspicious Indicators
        </h5>
      </div>
      <ul className="space-y-1.5">
        {indicators.map((item, idx) => (
          <li
            key={idx}
            className="flex items-start gap-2 text-xs text-slate-800 dark:text-slate-200 leading-snug"
          >
            <span className="w-1.5 h-1.5 rounded-full bg-rose-500 shrink-0 mt-1.5" />
            <span className="break-words">{String(item)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
