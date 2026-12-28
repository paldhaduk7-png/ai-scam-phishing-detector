import React from 'react';

/**
 * Loading skeleton displayed while the grounded Gemini RAG explanation is generating.
 */
export default function ExplanationSkeleton() {
  return (
    <div
      className="p-4 sm:p-5 rounded-2xl border border-blue-200/70 dark:border-blue-900/50 bg-white/80 dark:bg-[#0b111e] space-y-4 animate-pulse"
      role="status"
      aria-live="polite"
      aria-label="Generating AI explanation"
    >
      <div className="flex items-center gap-3">
        <div className="w-9 h-9 rounded-xl bg-blue-100 dark:bg-blue-950/80 shrink-0" />
        <div className="space-y-1.5 flex-1">
          <div className="h-4 w-44 rounded-md bg-slate-200 dark:bg-slate-800" />
          <div className="h-3 w-64 max-w-full rounded-md bg-slate-100 dark:bg-slate-800/70" />
        </div>
      </div>

      <div className="space-y-2 pt-1">
        <div className="h-3.5 w-full rounded bg-slate-200/80 dark:bg-slate-800/80" />
        <div className="h-3.5 w-11/12 rounded bg-slate-200/80 dark:bg-slate-800/80" />
        <div className="h-3.5 w-4/5 rounded bg-slate-200/70 dark:bg-slate-800/70" />
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
        <div className="h-20 rounded-xl bg-slate-100 dark:bg-slate-900 border border-slate-200/60 dark:border-slate-800" />
        <div className="h-20 rounded-xl bg-slate-100 dark:bg-slate-900 border border-slate-200/60 dark:border-slate-800" />
      </div>

      <p className="text-[11px] font-medium text-blue-600 dark:text-blue-400">
        Searching verified CERT-In &amp; RBI documents and generating grounded explanation...
      </p>
    </div>
  );
}
