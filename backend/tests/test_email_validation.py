"""
Unit and API tests for pre-analysis email validation.
Verifies empty, oversized, subject-only, too-short, control-character, and
symbols/numbers-only emails are rejected with HTTP 400 on both /api/v1/detect
and /api/v1/detect/dl before ML/DL inference or DB persistence.
"""

from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services.email_validator import (
    MAX_EMAIL_LENGTH,
    MAX_SUBJECT_LENGTH,
    validate_email_for_analysis,
)

client = TestClient(app)


@pytest.mark.parametrize(
    "valid_email",
    [
        "Dear Customer, unusual sign-in activity was detected on your account. Verify your identity immediately at http://secure-auth-login.xyz to avoid suspension.",
        "Kindly review the attached overdue invoice. Remit the remaining balance of $4,850 via bank transfer today.",
        "Hi team, please find attached the quarterly project review slides for tomorrow morning sprint sync.",
        "Subject: Urgent Notice\n\nPlease review your account activity and contact support.",
        "Subject: #12345\n\nYour invoice of ₹4,500 is ready for download.",
        "Line 1: Hello\nLine 2: Meeting at 3 PM\tConference Room B 🎉",
        "   Hello team, please check the updated doc.   ",
    ],
)
def test_validate_email_accepts_valid_inputs(valid_email: str):
    result = validate_email_for_analysis(valid_email)
    assert isinstance(result, str)
    assert len(result) > 0


@pytest.mark.parametrize(
    "bad_email,expected_fragment",
    [
        ("", "body content"),
        ("   \n\t  ", "body content"),
        ("Subject: Just a subject with no body", "body content"),
        ("Subject: Only header\n\n   ", "body content"),
        ("Subject: Header\n\nhi", "too short"),
        ("short", "too short"),
        ("1234567890123", "letters"),
        ("!!!!!?????-----", "letters"),
        ("a" * (MAX_EMAIL_LENGTH + 1), "too long"),
        ("Subject: " + "x" * (MAX_SUBJECT_LENGTH + 1) + "\n\nThis is a valid email body.", "subject is too long"),
        ("Hello\x00World valid email body", "control"),
        ("Test\x07message valid email body", "control"),
    ],
)
def test_validate_email_rejects_invalid_inputs(bad_email: str, expected_fragment: str):
    with pytest.raises(ValueError) as exc_info:
        validate_email_for_analysis(bad_email)
    assert expected_fragment in str(exc_info.value).lower()


def test_detect_api_rejects_subject_only_email_before_ml_and_db():
    with patch("app.main.detect_unified") as mock_detect:
        response = client.post(
            "/api/v1/detect",
            json={"content": "Subject: Urgent Account Alert", "content_type": "email"},
        )
    assert response.status_code == 400
    assert "body content" in response.json()["detail"].lower()
    mock_detect.assert_not_called()


def test_detect_api_rejects_symbols_only_email_before_ml_and_db():
    with patch("app.main.detect_unified") as mock_detect:
        response = client.post(
            "/api/v1/detect",
            json={"content": "123456789012345", "content_type": "email"},
        )
    assert response.status_code == 400
    assert "letters" in response.json()["detail"].lower()
    mock_detect.assert_not_called()


def test_detect_api_accepts_valid_email_and_calls_detector():
    fake_result = {
        "predicted_label": 0,
        "classification": "Safe / Legitimate Email",
        "score": -1.5,
        "score_type": "decision_function (LinearSVC)",
        "risk_percentage": 18.24,
        "is_phishing": False,
        "is_spam": None,
        "error": None,
    }
    mock_db = MagicMock()
    from app.database import get_db

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.main.detect_unified", return_value=fake_result) as mock_detect:
            response = client.post(
                "/api/v1/detect",
                json={
                    "content": "  Subject: Sprint Sync\n\nHi team, see you at 10 AM tomorrow.  ",
                    "content_type": "email",
                },
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    mock_detect.assert_called_once_with(
        "Subject: Sprint Sync\n\nHi team, see you at 10 AM tomorrow.",
        "email",
    )
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()


def test_detect_dl_api_rejects_invalid_email_before_inference():
    with (
        patch.object(settings, "disable_dl", False),
        patch("app.main.detect_email_dl") as mock_dl,
    ):
        response = client.post(
            "/api/v1/detect/dl",
            json={"content": "hi", "content_type": "email"},
        )
    assert response.status_code == 400
    assert "too short" in response.json()["detail"].lower()
    mock_dl.assert_not_called()
