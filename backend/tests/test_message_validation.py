"""
Unit and API tests for pre-analysis SMS / text message validation.
Verifies empty, oversized, too-short, control-character, and symbols/numbers-only
messages are rejected with HTTP 400 before ML inference or DB persistence.
"""

from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.message_validator import (
    MAX_MESSAGE_LENGTH,
    MIN_MESSAGE_LENGTH,
    validate_message_for_analysis,
)

client = TestClient(app)


@pytest.mark.parametrize(
    "valid_msg",
    [
        "You won a free iPhone 15 Pro! Claim your prize now: http://win-claim.xyz",
        "USPS: Your package #US9281 has failed delivery. Update address: http://usps-track-parcel.info",
        "Hey, are we still meeting for lunch at 12:30 today? Let me know!",
        "Your OTP is 482910. Do NOT share it with anyone.",
        "Line 1: Alert\nLine 2: Call 555-0199\tnow!",
        "Win ₹50,000 today 🎉 click here",
        "  Hello there!  ",
    ],
)
def test_validate_message_accepts_valid_inputs(valid_msg: str):
    result = validate_message_for_analysis(valid_msg)
    assert isinstance(result, str)
    assert len(result) >= MIN_MESSAGE_LENGTH


@pytest.mark.parametrize(
    "bad_msg,expected_fragment",
    [
        ("", "enter a message"),
        ("   \n\t  ", "enter a message"),
        ("hi", "too short"),
        ("a", "too short"),
        ("1234", "too short"),
        ("1234567890", "letters"),
        ("!!!!!?????", "letters"),
        ("------", "letters"),
        ("a" * (MAX_MESSAGE_LENGTH + 1), "too long"),
        ("Hello\x00World", "control"),
        ("Test\x07message", "control"),
    ],
)
def test_validate_message_rejects_invalid_inputs(bad_msg: str, expected_fragment: str):
    with pytest.raises(ValueError) as exc_info:
        validate_message_for_analysis(bad_msg)
    assert expected_fragment in str(exc_info.value).lower()


def test_detect_api_rejects_short_sms_before_ml_and_db():
    with patch("app.main.detect_unified") as mock_detect:
        response = client.post(
            "/api/v1/detect",
            json={"content": "hi", "content_type": "sms"},
        )
    assert response.status_code == 400
    assert "too short" in response.json()["detail"].lower()
    mock_detect.assert_not_called()


def test_detect_api_rejects_symbols_only_sms_before_ml_and_db():
    with patch("app.main.detect_unified") as mock_detect:
        response = client.post(
            "/api/v1/detect",
            json={"content": "1234567890", "content_type": "sms"},
        )
    assert response.status_code == 400
    assert "letters" in response.json()["detail"].lower()
    mock_detect.assert_not_called()


def test_detect_api_rejects_oversized_sms_before_ml_and_db():
    with patch("app.main.detect_unified") as mock_detect:
        response = client.post(
            "/api/v1/detect",
            json={"content": "a" * (MAX_MESSAGE_LENGTH + 10), "content_type": "sms"},
        )
    assert response.status_code == 400
    assert "too long" in response.json()["detail"].lower()
    mock_detect.assert_not_called()


def test_detect_api_accepts_valid_sms_and_calls_detector():
    fake_result = {
        "predicted_label": 0,
        "classification": "Safe / Ham SMS",
        "score": -1.2,
        "score_type": "decision_function (LinearSVC)",
        "risk_percentage": 23.15,
        "is_phishing": False,
        "is_spam": False,
        "error": None,
    }
    mock_db = MagicMock()
    from app.database import get_db

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.main.detect_unified", return_value=fake_result) as mock_detect:
            response = client.post(
                "/api/v1/detect",
                json={"content": "  Hey, are we still meeting at 5?  ", "content_type": "sms"},
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    mock_detect.assert_called_once_with("Hey, are we still meeting at 5?", "sms")
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()
