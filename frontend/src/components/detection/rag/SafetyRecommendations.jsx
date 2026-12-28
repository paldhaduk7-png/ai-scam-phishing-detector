import React from 'react';
import { ShieldCheck } from 'lucide-react';

/**
 * Renders actionable safety recommendations returned by the RAG explanation as plain text.
 */
export default function SafetyRecommendations({ actions = [] }) {
  if (!Array.isArray(actions) || actions.length === 0) {
    return null;
  }

  return (
    <div className="p-3.5 rounded-xl bg-emerald-50/60 dark:bg-emerald-950/20 border border-emerald-200/70 dark:border-emerald-900/40 space-y-2">
      <div className="flex items-center gap-1.5">
        <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" />
        <h5 className="text-[11px] font-bold uppercase tracking-wider text-emerald-800 dark:text-emerald-300">
          Recommended Safety Actions
        </h5>
      </div>
      <ul className="space-y-1.5">
        {actions.map((action, idx) => (
          <li
            key={idx}
            className="flex items-start gap-2 text-xs text-slate-800 dark:text-slate-200 leading-snug"
          >
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0 mt-1.5" />
            <span className="break-words">{String(action)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
