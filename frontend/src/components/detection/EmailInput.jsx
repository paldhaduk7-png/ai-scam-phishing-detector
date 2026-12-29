import React, { useState } from 'react';
import { Search, Cpu, Sparkles, Mail, AlertCircle } from 'lucide-react';
import Button from '../common/Button';

const MAX_SUBJECT_LENGTH = 500;
const MIN_BODY_LENGTH = 10;
const MIN_LETTER_COUNT = 3;

function hasInvalidControlChars(str) {
  for (let i = 0; i < str.length; i += 1) {
    const code = str.charCodeAt(i);
    if (code <= 8 || code === 11 || code === 12 || (code >= 14 && code <= 31) || code === 127) {
      return true;
    }
  }
  return false;
}

function validateEmailInput(subject, content, maxBodyLength) {
  const errors = { subject: '', body: '' };

  const cleanedSubject = (subject || '').trim();
  if (cleanedSubject.length > MAX_SUBJECT_LENGTH) {
    errors.subject = `Email subject is too long. Maximum allowed length is ${MAX_SUBJECT_LENGTH} characters.`;
  } else if (cleanedSubject && hasInvalidControlChars(cleanedSubject)) {
    errors.subject = 'Email subject contains invalid control characters.';
  }

  const cleanedBody = (content || '').trim();
  if (!cleanedBody) {
    errors.body = 'Please enter email body content to analyze.';
  } else if (cleanedBody.length > maxBodyLength) {
    errors.body = `Email body is too long. Maximum allowed length is ${maxBodyLength} characters.`;
  } else if (hasInvalidControlChars(cleanedBody)) {
    errors.body = 'Email body contains invalid control characters.';
  } else if (cleanedBody.length < MIN_BODY_LENGTH) {
    errors.body = `Email body is too short. Please enter at least ${MIN_BODY_LENGTH} characters.`;
  } else {
    let letterCount = 0;
    for (let i = 0; i < cleanedBody.length; i += 1) {
      if (/\p{L}/u.test(cleanedBody[i])) {
        letterCount += 1;
        if (letterCount >= MIN_LETTER_COUNT) break;
      }
    }
    if (letterCount < MIN_LETTER_COUNT) {
      errors.body = 'Please enter meaningful email text containing letters (not just numbers or symbols).';
    }
  }

  return errors;
}

/**
 * EmailInput component with dual-engine model selection (Traditional ML vs. Bi-LSTM),
 * subject line input, email body textarea, validation, and character limits.
 */
const isDLDisabled =
  import.meta.env.VITE_DISABLE_DL === 'true' ||
  (import.meta.env.PROD && import.meta.env.VITE_DISABLE_DL !== 'false');

export default function EmailInput({
  subject = '',
  content = '',
  onSubjectChange,
  onContentChange,
  onSubmit,
  isLoading = false,
  maxLength = 2000,
  emailModel = 'ml',
  onEmailModelChange,
}) {
  const [errors, setErrors] = useState({ subject: '', body: '' });

  const handleSubjectChange = (e) => {
    const nextValue = e.target.value;
    if (errors.subject) setErrors((prev) => ({ ...prev, subject: '' }));
    onSubjectChange?.(nextValue);
  };

  const handleBodyChange = (e) => {
    const nextValue = e.target.value;
    if (errors.body) setErrors((prev) => ({ ...prev, body: '' }));
    onContentChange?.(nextValue);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const nextErrors = validateEmailInput(subject, content, maxLength);
    if (nextErrors.subject || nextErrors.body) {
      setErrors(nextErrors);
      return;
    }
    setErrors({ subject: '', body: '' });
    onSubmit?.();
  };

  const isBodyNearLimit = content.length >= maxLength * 0.9;
  const isSubjectNearLimit = subject.length >= MAX_SUBJECT_LENGTH * 0.9;

  return (
    <form
      noValidate
      onSubmit={handleSubmit}
      className="space-y-4 text-left"
    >
      {/* Subject Line */}
      <div>
        <div className="flex items-center justify-between mb-1.5">
          <label
            htmlFor="email-subject-input"
            className="flex items-center gap-1.5 text-xs sm:text-sm font-semibold text-slate-800 dark:text-slate-200"
          >
            <Mail className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            <span>Email Subject (Optional)</span>
          </label>
          {isSubjectNearLimit && (
            <span
              className={`text-[11px] font-medium ${
                subject.length >= MAX_SUBJECT_LENGTH
                  ? 'text-red-500 dark:text-red-400 font-semibold'
                  : 'text-amber-600 dark:text-amber-400'
              }`}
            >
              {subject.length} / {MAX_SUBJECT_LENGTH}
            </span>
          )}
        </div>
        <input
          id="email-subject-input"
          type="text"
          maxLength={MAX_SUBJECT_LENGTH}
          value={subject}
          onChange={handleSubjectChange}
          placeholder="e.g. URGENT: Verification required for your account access"
          aria-invalid={Boolean(errors.subject)}
          aria-describedby={errors.subject ? 'email-subject-error' : undefined}
          className={`w-full px-4 py-2.5 bg-slate-50/80 dark:bg-[#070b13] border rounded-xl text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 transition-all duration-150 ${
            errors.subject
              ? 'border-red-400 dark:border-red-500/70 focus-visible:ring-red-500/20 focus-visible:border-red-500'
              : 'border-slate-200/90 dark:border-slate-800/90 focus-visible:ring-blue-500/20 focus-visible:border-blue-500'
          }`}
        />
        {errors.subject && (
          <p
            id="email-subject-error"
            role="alert"
            className="mt-2 flex items-start gap-1.5 text-xs font-medium text-red-600 dark:text-red-400"
          >
            <AlertCircle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
            <span>{errors.subject}</span>
          </p>
        )}
      </div>

      {/* Email Body Content */}
      <div>
        <div className="flex items-center justify-between mb-1.5">
          <label
            htmlFor="email-body-input"
            className="block text-xs sm:text-sm font-semibold text-slate-800 dark:text-slate-200"
          >
            Email Body Content <span className="text-red-500 font-bold">*</span>
          </label>
          <span
            className={`text-[11px] font-medium ${
              content.length >= maxLength
                ? 'text-red-500 dark:text-red-400 font-semibold'
                : isBodyNearLimit
                ? 'text-amber-600 dark:text-amber-400'
                : 'text-slate-400 dark:text-slate-500'
            }`}
          >
            {content.length} / {maxLength} chars
          </span>
        </div>

        <div className="relative">
          <textarea
            id="email-body-input"
            rows={4}
            maxLength={maxLength}
            value={content}
            onChange={handleBodyChange}
            placeholder="Paste full email text, including headers or suspicious link references..."
            aria-invalid={Boolean(errors.body)}
            aria-describedby={errors.body ? 'email-body-error' : undefined}
            className={`w-full p-3.5 bg-slate-50/80 dark:bg-[#070b13] border rounded-2xl text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 resize-none transition-all duration-150 leading-relaxed ${
              errors.body
                ? 'border-red-400 dark:border-red-500/70 focus-visible:ring-red-500/20 focus-visible:border-red-500'
                : 'border-slate-200/90 dark:border-slate-800/90 focus-visible:ring-blue-500/20 focus-visible:border-blue-500'
            }`}
          />
        </div>

        {errors.body && (
          <p
            id="email-body-error"
            role="alert"
            className="mt-2 flex items-start gap-1.5 text-xs font-medium text-red-600 dark:text-red-400"
          >
            <AlertCircle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
            <span>{errors.body}</span>
          </p>
        )}
      </div>

      {/* Action Row: Engine Selector + Analyze Email Button */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-1">
        {!isDLDisabled ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 shrink-0">
              Engine:
            </span>
            <div
              role="radiogroup"
              aria-label="Detection Model"
              className="inline-flex p-1 bg-slate-100/90 dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 rounded-xl gap-1"
            >
              <button
                type="button"
                role="radio"
                aria-checked={emailModel === 'ml'}
                onClick={() => onEmailModelChange?.('ml')}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 cursor-pointer ${
                  emailModel === 'ml'
                    ? 'bg-white dark:bg-[#1e293b] text-blue-700 dark:text-blue-300 shadow-xs border border-slate-200/90 dark:border-slate-700 font-bold'
                    : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
                title="Traditional ML — Fast TF-IDF + LinearSVC classification"
              >
                <Cpu className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400 shrink-0" />
                <span>Traditional ML</span>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={emailModel === 'dl'}
                onClick={() => onEmailModelChange?.('dl')}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 cursor-pointer ${
                  emailModel === 'dl'
                    ? 'bg-white dark:bg-[#1e293b] text-indigo-700 dark:text-indigo-300 shadow-xs border border-indigo-200/90 dark:border-indigo-800/80 font-bold'
                    : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
                title="Bi-LSTM Neural Net — Deep Learning Sequence Analysis"
              >
                <Sparkles className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400 shrink-0" />
                <span>Bi-LSTM Net</span>
              </button>
            </div>
          </div>
        ) : (
          <div className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400 font-medium">
            <Cpu className="w-3.5 h-3.5 text-blue-500" />
            <span>Traditional ML (TF-IDF + LinearSVC)</span>
          </div>
        )}

        <Button
          type="submit"
          variant="primary"
          size="md"
          icon={Search}
          isLoading={isLoading}
          disabled={!content.trim() || isLoading}
          className="w-full sm:w-auto px-6 py-2.5 rounded-xl font-semibold shadow-xs shadow-blue-600/25 shrink-0 justify-center"
        >
          Analyze Email
        </Button>
      </div>
    </form>
  );
}
