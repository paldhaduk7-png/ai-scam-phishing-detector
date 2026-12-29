"""
Pre-Analysis Message / SMS Validation Service.
Validates user-submitted SMS/text messages before invoking ML detection or persisting to history.
Rejects empty strings, oversized inputs, invalid control characters, too-short text, and
symbols/numbers-only noise while allowing legitimate SMS content (URLs, emojis, currency,
punctuation, and line breaks).
"""

import re

MIN_MESSAGE_LENGTH = 5
MAX_MESSAGE_LENGTH = 1000
MIN_LETTER_COUNT = 2

# Reject ASCII control chars except tab (\x09), newline (\x0a), and carriage return (\x0d)
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def validate_message_for_analysis(raw_text: str) -> str:
    """
    Validates and trims an SMS / text message prior to spam/phishing analysis.

    Args:
        raw_text: Raw user-supplied message content.

    Returns:
        Trimmed message string ready for ML inference.

    Raises:
        ValueError: With a clear, user-facing message when validation fails.
    """
    if not isinstance(raw_text, str):
        raise ValueError("Message must be a valid text string.")

    cleaned = raw_text.strip()
    if not cleaned:
        raise ValueError("Please enter a message or SMS to analyze.")

    if len(cleaned) > MAX_MESSAGE_LENGTH:
        raise ValueError(
            f"Message is too long. Maximum allowed length is {MAX_MESSAGE_LENGTH} characters."
        )

    if _CONTROL_CHAR_PATTERN.search(cleaned):
        raise ValueError("Message contains invalid control characters.")

    if len(cleaned) < MIN_MESSAGE_LENGTH:
        raise ValueError(
            f"Message is too short. Please enter at least {MIN_MESSAGE_LENGTH} characters."
        )

    letter_count = sum(1 for ch in cleaned if ch.isalpha())
    if letter_count < MIN_LETTER_COUNT:
        raise ValueError(
            "Please enter a meaningful text message containing letters (not just numbers or symbols)."
        )

    return cleaned
