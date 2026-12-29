"""
Pre-Analysis Email Validation Service.
Validates user-submitted email content before invoking ML/DL detection or persisting to history.
Rejects empty strings, oversized inputs, invalid control characters, subject-only payloads
with empty/too-short bodies, and symbols/numbers-only noise while allowing legitimate email
content (headers, URLs, emojis, currency, punctuation, and line breaks).
"""

import re

MAX_SUBJECT_LENGTH = 500
MIN_BODY_LENGTH = 10
MAX_EMAIL_LENGTH = 5000
MIN_LETTER_COUNT = 3

# Reject ASCII control chars except tab (\x09), newline (\x0a), and carriage return (\x0d)
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _extract_subject_and_body(cleaned: str) -> tuple[str | None, str]:
    """
    If the text begins with a 'Subject:' line, split it from the email body.
    Otherwise return (None, cleaned).
    """
    if cleaned.startswith("Subject:"):
        parts = cleaned.split("\n", 1)
        subject = parts[0][len("Subject:"):].strip()
        body = parts[1].strip() if len(parts) > 1 else ""
        return subject, body
    return None, cleaned


def validate_email_for_analysis(raw_text: str) -> str:
    """
    Validates and trims email content prior to phishing analysis.

    Args:
        raw_text: Raw user-supplied email text (optionally prefixed with 'Subject: ...').

    Returns:
        Trimmed email string ready for ML/DL inference.

    Raises:
        ValueError: With a clear, user-facing message when validation fails.
    """
    if not isinstance(raw_text, str):
        raise ValueError("Email content must be a valid text string.")

    cleaned = raw_text.strip()
    if not cleaned:
        raise ValueError("Please enter email body content to analyze.")

    if len(cleaned) > MAX_EMAIL_LENGTH:
        raise ValueError(
            f"Email content is too long. Maximum allowed length is {MAX_EMAIL_LENGTH} characters."
        )

    if _CONTROL_CHAR_PATTERN.search(cleaned):
        raise ValueError("Email content contains invalid control characters.")

    subject, body = _extract_subject_and_body(cleaned)

    if subject is not None and len(subject) > MAX_SUBJECT_LENGTH:
        raise ValueError(
            f"Email subject is too long. Maximum allowed length is {MAX_SUBJECT_LENGTH} characters."
        )

    if not body:
        raise ValueError("Please enter email body content to analyze.")

    if len(body) < MIN_BODY_LENGTH:
        raise ValueError(
            f"Email body is too short. Please enter at least {MIN_BODY_LENGTH} characters."
        )

    letter_count = sum(1 for ch in body if ch.isalpha())
    if letter_count < MIN_LETTER_COUNT:
        raise ValueError(
            "Please enter meaningful email text containing letters (not just numbers or symbols)."
        )

    return cleaned
