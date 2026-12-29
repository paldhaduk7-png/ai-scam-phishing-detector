import React, { useState } from 'react';
import { Search, Link as LinkIcon, Globe, AlertCircle } from 'lucide-react';
import Button from '../common/Button';

const MAX_URL_LENGTH = 2048;
const ALLOWED_SCHEMES = new Set(['http', 'https']);
const LOCAL_HOSTNAMES = new Set(['localhost', '127.0.0.1', '0.0.0.0', '::1']);
const SCHEME_PATTERN = /^([a-zA-Z][a-zA-Z0-9+.-]*):/;
const DOMAIN_LABEL_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const TLD_PATTERN = /^(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$/;
const IPV4_PATTERN = /^(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}$/;

function hasControlChars(str) {
  for (let i = 0; i < str.length; i += 1) {
    const code = str.charCodeAt(i);
    if (code <= 31 || code === 127) return true;
  }
  return false;
}

function isValidIp(host) {
  const cleaned = host.replace(/^\[|\]$/g, '');
  if (IPV4_PATTERN.test(cleaned)) return true;
  if (cleaned.includes(':')) {
    try {
      new URL(`http://[${cleaned}]`);
      return true;
    } catch {
      return false;
    }
  }
  return false;
}

function validateUrlInput(rawValue) {
  const cleaned = (rawValue || '').trim();
  if (!cleaned) {
    return 'Please enter a URL to scan.';
  }
  if (cleaned.length > MAX_URL_LENGTH) {
    return `URL is too long. Maximum allowed length is ${MAX_URL_LENGTH} characters.`;
  }
  if (hasControlChars(cleaned)) {
    return 'URL contains invalid control characters.';
  }
  if (/\s/.test(cleaned)) {
    return 'URL must not contain spaces. Please enter a single valid web address.';
  }

  const schemeMatch = cleaned.match(SCHEME_PATTERN);
  let hasExplicitScheme = false;
  if (schemeMatch) {
    const candidateScheme = schemeMatch[1].toLowerCase();
    const remainder = cleaned.slice(schemeMatch[0].length);
    const isHostPort = /^\d+(?:\/|$|\?|#)/.test(remainder) && !ALLOWED_SCHEMES.has(candidateScheme);
    if (!isHostPort) {
      hasExplicitScheme = true;
      if (!ALLOWED_SCHEMES.has(candidateScheme)) {
        return `Unsupported URL scheme '${candidateScheme}:'. Only http:// and https:// URLs are allowed.`;
      }
    }
  }

  if (hasExplicitScheme && !/^https?:\/\//i.test(cleaned)) {
    return 'Invalid URL format. Use http:// or https:// followed by a valid domain.';
  }

  let parsed;
  try {
    parsed = new URL(hasExplicitScheme ? cleaned : `https://${cleaned}`);
  } catch {
    return 'Malformed URL. Please enter a valid web address (e.g. example.com).';
  }

  const port = parsed.port ? Number(parsed.port) : null;
  if (port !== null && (Number.isNaN(port) || port < 1 || port > 65535)) {
    return 'Invalid port number in URL. Port must be between 1 and 65535.';
  }

  const hostname = (parsed.hostname || '').toLowerCase();
  if (!hostname) {
    return 'URL must include a valid domain name or IP address (e.g. https://example.com).';
  }

  if (LOCAL_HOSTNAMES.has(hostname) || isValidIp(hostname)) {
    return '';
  }

  if (hostname.length > 253) {
    return 'Domain name is too long (maximum 253 characters).';
  }
  if (hostname.startsWith('.') || hostname.endsWith('.') || hostname.includes('..')) {
    return 'Invalid URL domain format. Please check for misplaced or repeated dots.';
  }
  if (!hostname.includes('.')) {
    return 'Please enter a complete domain name (e.g. example.com or https://example.com).';
  }

  const labels = hostname.split('.');
  for (const label of labels) {
    if (!label || label.length > 63 || !DOMAIN_LABEL_PATTERN.test(label)) {
      return 'URL domain contains invalid characters or misplaced hyphens.';
    }
  }

  const tld = labels[labels.length - 1];
  if (!TLD_PATTERN.test(tld)) {
    return 'Invalid top-level domain (TLD). Please enter a valid web address (e.g. example.com).';
  }

  return '';
}

/**
 * UrlInput component for scanning URLs, web links, and domain names for phishing and typosquatting.
 * Supports both full protocols (https://) and bare domains (google.com).
 */
export default function UrlInput({
  value = '',
  onChange,
  onSubmit,
  isLoading = false,
}) {
  const [validationError, setValidationError] = useState('');

  const handleChange = (e) => {
    const nextValue = e.target.value;
    if (validationError) setValidationError('');
    onChange(nextValue);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const error = validateUrlInput(value);
    if (error) {
      setValidationError(error);
      return;
    }
    setValidationError('');
    onSubmit?.();
  };

  return (
    <form
      noValidate
      onSubmit={handleSubmit}
      className="space-y-4 text-left"
    >
      <div>
        <label
          htmlFor="url-scanner-input"
          className="flex items-center gap-1.5 text-xs sm:text-sm font-semibold text-slate-800 dark:text-slate-200 mb-2"
        >
          <Globe className="w-4 h-4 text-blue-600 dark:text-blue-400" />
          <span>Web Address or Domain</span>
          <span className="text-red-500 font-bold">*</span>
        </label>

        <div className="relative">
          <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400 dark:text-slate-500">
            <LinkIcon className="w-4 h-4" />
          </div>
          <input
            id="url-scanner-input"
            type="text"
            inputMode="url"
            value={value}
            onChange={handleChange}
            placeholder="e.g. google.com or http://scam-offer.com/claim-prize"
            autoComplete="off"
            spellCheck="false"
            aria-invalid={Boolean(validationError)}
            aria-describedby={validationError ? 'url-scanner-error' : undefined}
            className={`w-full pl-10 pr-4 py-2.5 bg-slate-50/80 dark:bg-[#070b13] border rounded-xl text-sm font-mono text-slate-900 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 transition-all duration-150 ${
              validationError
                ? 'border-red-400 dark:border-red-500/70 focus-visible:ring-red-500/20 focus-visible:border-red-500'
                : 'border-slate-200/90 dark:border-slate-800/90 focus-visible:ring-blue-500/20 focus-visible:border-blue-500'
            }`}
          />
        </div>

        {validationError && (
          <p
            id="url-scanner-error"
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
          Scan URL
        </Button>
      </div>
    </form>
  );
}
