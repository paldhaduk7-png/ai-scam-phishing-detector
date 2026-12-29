import React, { useState } from 'react';
import { Search, MessageSquare, AlertCircle } from 'lucide-react';
import Button from '../common/Button';

const MIN_MESSAGE_LENGTH = 5;
const MIN_LETTER_COUNT = 2;

function hasInvalidControlChars(str) {
  for (let i = 0; i < str.length; i += 1) {
    const code = str.charCodeAt(i);
    if ((code <= 8) || code === 11 || code === 12 || (code >= 14 && code <= 31) || code === 127) {
      return true;
    }
  }
  return false;
}

function validateMessageInput(rawValue, maxLength) {
  const cleaned = (rawValue || '').trim();
  if (!cleaned) {
    return 'Please enter a message or SMS to analyze.';
  }
  if (cleaned.length > maxLength) {
    return `Message is too long. Maximum allowed length is ${maxLength} characters.`;
  }
  if (hasInvalidControlChars(cleaned)) {
    return 'Message contains invalid control characters.';
  }
  if (cleaned.length < MIN_MESSAGE_LENGTH) {
    return `Message is too short. Please enter at least ${MIN_MESSAGE_LENGTH} characters.`;
  }

  let letterCount = 0;
  for (let i = 0; i < cleaned.length; i += 1) {
    if (/\p{L}/u.test(cleaned[i])) {
      letterCount += 1;
      if (letterCount >= MIN_LETTER_COUNT) break;
    }
  }
  if (letterCount < MIN_LETTER_COUNT) {
    return 'Please enter a meaningful text message containing letters (not just numbers or symbols).';
  }

  return '';
}

/**
 * MessageInput component for scanning SMS, text messages, and mobile chat threats.
 */
export default function MessageInput({
  value = '',
  onChange,
  onSubmit,
  isLoading = false,
  maxLength = 1000,
}) {
  const [validationError, setValidationError] = useState('');

  const handleChange = (e) => {
    const nextValue = e.target.value;
    if (validationError) setValidationError('');
    onChange(nextValue);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const error = validateMessageInput(value, maxLength);
    if (error) {
      setValidationError(error);
      return;
    }
    setValidationError('');
    onSubmit?.();
  };

  const isNearLimit = value.length >= maxLength * 0.9;

  return (
    <form
      noValidate
      onSubmit={handleSubmit}
      className="space-y-4 text-left"
    >
      <div>
        <div className="flex items-center justify-between mb-1.5">
          <label
            htmlFor="sms-message-input"
            className="flex items-center gap-1.5 text-xs sm:text-sm font-semibold text-slate-800 dark:text-slate-200"
          >
            <MessageSquare className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            <span>Message or SMS Content</span>
            <span className="text-red-500 font-bold">*</span>
          </label>
          <span
            className={`text-[11px] font-medium ${
              value.length >= maxLength
                ? 'text-red-500 dark:text-red-400 font-semibold'
                : isNearLimit
                ? 'text-amber-600 dark:text-amber-400'
                : 'text-slate-400 dark:text-slate-500'
            }`}
          >
            {value.length} / {maxLength} chars
          </span>
        </div>

        <div className="relative">
          <textarea
            id="sms-message-input"
            rows={4}
            maxLength={maxLength}
            value={value}
            onChange={handleChange}
            placeholder="Paste or type suspicious text message, prize notification, or banking alert here..."
            aria-invalid={Boolean(validationError)}
            aria-describedby={validationError ? 'sms-message-error' : undefined}
            className={`w-full p-3.5 bg-slate-50/80 dark:bg-[#070b13] border rounded-2xl text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 resize-none transition-all duration-150 leading-relaxed ${
              validationError
                ? 'border-red-400 dark:border-red-500/70 focus-visible:ring-red-500/20 focus-visible:border-red-500'
                : 'border-slate-200/90 dark:border-slate-800/90 focus-visible:ring-blue-500/20 focus-visible:border-blue-500'
            }`}
          />
        </div>

        {validationError && (
          <p
            id="sms-message-error"
            role="alert"
            className="mt-2 flex items-start gap-1.5 text-xs font-medium text-red-600 dark:text-red-400"
          >
            <AlertCircle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
            <span>{validationError}</span>
          </p>
        )}
      </div>

      <div className="flex items-center justify-between pt-1">
        <Button
          type="submit"
          variant="primary"
          size="md"
          icon={Search}
          isLoading={isLoading}
          disabled={!value.trim() || isLoading}
          className="w-full sm:w-auto px-6 py-2.5 rounded-xl font-semibold shadow-xs shadow-blue-600/25 justify-center"
        >
          Analyze Message
        </Button>
      </div>
    </form>
  );
}
