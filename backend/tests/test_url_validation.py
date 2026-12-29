"""
Unit and API tests for pre-analysis URL validation and normalization.
Verifies malformed URLs, unsafe schemes, invalid ports, spaces, and non-domain text
are rejected with HTTP 400 before ML inference or DB persistence.
"""

import socket
from unittest.mock import MagicMock, patch
import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.url_validator import (
    MAX_URL_LENGTH,
    check_url_accessibility,
    validate_url_for_analysis,
)

client = TestClient(app)


@pytest.mark.parametrize(
    "raw_url",
    [
        "google.com",
        "https://example.com/login?a=1",
        "http://paypal-security-verify.xyz/signin",
        "HTTP://EXAMPLE.COM/path",
        "http://192.168.1.1/test",
        "http://192.168.1.1:8080/login",
        "localhost:5173",
        "http://localhost:8000/health",
        "https://xn--pple-43d.com/login",
        "  https://github.com/openai  ",
    ],
)
def test_validate_url_accepts_valid_inputs(raw_url: str):
    result = validate_url_for_analysis(raw_url)
    assert isinstance(result, str)
    assert len(result) > 0


@pytest.mark.parametrize(
    "bad_url,expected_fragment",
    [
        ("", "empty"),
        ("   ", "empty"),
        ("hello world", "spaces"),
        ("http://example.com/a b", "spaces"),
        ("http://", "domain"),
        ("https://", "domain"),
        ("javascript:alert(1)", "scheme"),
        ("data:text/html,<script>alert(1)</script>", "scheme"),
        ("ftp://files.example.com", "scheme"),
        ("justaword", "domain"),
        ("http://-bad.com", "invalid characters"),
        ("http://bad..com", "dots"),
        ("https://example.com:99999", "port"),
        ("https://example.com:0", "port"),
        ("https://example.com/" + "a" * MAX_URL_LENGTH, "too long"),
        ("https://example.com/\x00test", "control"),
    ],
)
def test_validate_url_rejects_invalid_inputs(bad_url: str, expected_fragment: str):
    with pytest.raises(ValueError) as exc_info:
        validate_url_for_analysis(bad_url)
    assert expected_fragment in str(exc_info.value).lower()


def test_detect_api_rejects_invalid_url_before_ml_and_db():
    with patch("app.main.detect_unified") as mock_detect:
        response = client.post(
            "/api/v1/detect",
            json={"content": "hello world", "content_type": "url"},
        )
    assert response.status_code == 400
    assert "spaces" in response.json()["detail"].lower()
    mock_detect.assert_not_called()


def test_detect_api_rejects_javascript_scheme_before_ml_and_db():
    with patch("app.main.detect_unified") as mock_detect:
        response = client.post(
            "/api/v1/detect",
            json={"content": "javascript:alert(1)", "content_type": "url"},
        )
    assert response.status_code == 400
    assert "scheme" in response.json()["detail"].lower()
    mock_detect.assert_not_called()


def test_detect_api_accepts_valid_url_and_calls_detector():
    fake_result = {
        "predicted_label": 0,
        "classification": "Safe / Legitimate URL",
        "score": 0.02,
        "score_type": "probability (predict_proba)",
        "risk_percentage": 2.0,
        "is_phishing": False,
        "is_spam": None,
        "error": None,
    }
    mock_db = MagicMock()
    from app.database import get_db

    app.dependency_overrides[get_db] = lambda: mock_db
    fake_reachability = {
        "is_accessible": True,
        "status": "accessible",
        "message": None,
    }
    try:
        with (
            patch("app.main.check_url_accessibility", return_value=fake_reachability) as mock_check,
            patch("app.main.detect_unified", return_value=dict(fake_result)) as mock_detect,
        ):
            response = client.post(
                "/api/v1/detect",
                json={"content": "HTTP://Example.COM/login", "content_type": "url"},
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    body = response.json()
    assert body["is_accessible"] is True
    assert body["reachability_status"] == "accessible"
    assert body["is_phishing"] is False
    mock_check.assert_called_once_with("http://example.com/login")
    mock_detect.assert_called_once_with("http://example.com/login", "url")
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()


def test_check_url_accessibility_reports_unresolvable_domain():
    with patch("app.services.url_validator.socket.getaddrinfo", side_effect=socket.gaierror("NXDOMAIN")):
        res = check_url_accessibility("https://pggggggg.com")
    assert res["is_accessible"] is False
    assert res["status"] == "dns_not_found"
    assert "pggggggg.com" in res["message"]


def test_detect_api_analyzes_and_flags_nonexistent_url_as_phishing():
    fake_ml_result = {
        "predicted_label": 0,
        "classification": "Safe / Legitimate URL",
        "score": 0.05,
        "score_type": "probability (predict_proba)",
        "risk_percentage": 5.0,
        "is_phishing": False,
        "is_spam": None,
        "error": None,
    }
    mock_db = MagicMock()
    from app.database import get_db

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with (
            patch("app.services.url_validator.socket.getaddrinfo", side_effect=socket.gaierror("NXDOMAIN")),
            patch("app.main.detect_unified", return_value=fake_ml_result) as mock_detect,
        ):
            response = client.post(
                "/api/v1/detect",
                json={"content": "https://pggggggg.com", "content_type": "url"},
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    body = response.json()
    mock_detect.assert_called_once_with("https://pggggggg.com", "url")
    assert body["is_phishing"] is True
    assert body["predicted_label"] == 1
    assert body["risk_percentage"] == 75.0
    assert body["is_accessible"] is False
    assert body["reachability_status"] == "dns_not_found"
    assert "non-existent" in body["classification"].lower()
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()


def test_check_url_accessibility_reports_connect_error():
    fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    with (
        patch("app.services.url_validator.socket.getaddrinfo", return_value=fake_addr),
        patch("app.services.url_validator.httpx.Client.head", side_effect=httpx.ConnectError("refused")),
    ):
        res = check_url_accessibility("https://dead-host-example.com")
    assert res["is_accessible"] is False
    assert res["status"] == "unreachable"
    assert "not accessible" in res["message"].lower()


def test_check_url_accessibility_reports_connect_timeout():
    fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    with (
        patch("app.services.url_validator.socket.getaddrinfo", return_value=fake_addr),
        patch("app.services.url_validator.httpx.Client.head", side_effect=httpx.ConnectTimeout("timeout")),
    ):
        res = check_url_accessibility("https://slow-host-example.com")
    assert res["is_accessible"] is False
    assert res["status"] == "timeout"
    assert "timed out" in res["message"].lower()


def test_check_url_accessibility_accepts_any_http_response():
    fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    fake_response = MagicMock(status_code=403)
    with (
        patch("app.services.url_validator.socket.getaddrinfo", return_value=fake_addr),
        patch("app.services.url_validator.httpx.Client.head", return_value=fake_response),
    ):
        res = check_url_accessibility("https://example.com")
    assert res["is_accessible"] is True
    assert res["status"] == "accessible"


def test_check_url_accessibility_skips_private_ip_ssrf():
    fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
    with (
        patch("app.services.url_validator.socket.getaddrinfo", return_value=fake_addr),
        patch("app.services.url_validator.httpx.Client.head") as mock_head,
    ):
        res = check_url_accessibility("https://internal.example.com")
    mock_head.assert_not_called()
    assert res["is_accessible"] is None
    assert res["status"] == "skipped"


def test_check_url_accessibility_bare_domain_falls_back_to_http():
    fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    with (
        patch("app.services.url_validator.socket.getaddrinfo", return_value=fake_addr),
        patch(
            "app.services.url_validator.httpx.Client.head",
            side_effect=[httpx.ConnectError("no tls"), MagicMock(status_code=200)],
        ) as mock_head,
    ):
        res = check_url_accessibility("example.com")
    assert res["is_accessible"] is True
    assert res["status"] == "accessible"
    assert mock_head.call_count == 2
    assert mock_head.call_args_list[0].args[0] == "https://example.com"
    assert mock_head.call_args_list[1].args[0] == "http://example.com"
