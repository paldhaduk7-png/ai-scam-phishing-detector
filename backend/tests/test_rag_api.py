"""Automated API tests for STEP 10 RAG FastAPI endpoints (rag.py)."""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_db
from app.main import app
from app.routers import rag as rag_router
from app.services.auth_service import get_current_admin_user, get_optional_current_user
from app.services.rag.rag_schemas import SourceCitation, ThreatExplanationResponse


def _sample_response(
    content_type: str = "email",
    label: str = "Phishing / Scam Email",
    score: float = 0.94,
    success: bool = True,
    grounding: str = "grounded",
    retrieved: int = 2,
    error: str | None = None,
) -> ThreatExplanationResponse:
    return ThreatExplanationResponse(
        success=success,
        content_type=content_type,
        detection_label=label,
        confidence_score=score,
        explanation="Explanation grounded in official CERT-In and RBI guidance.",
        suspicious_indicators=["Urgent claim", "Unverified link"] if "Phishing" in label else [],
        recommended_actions=["Verify via official channels."],
        citations=[
            SourceCitation(
                chunk_id="rbi_beware_p006_c000_2222bbbb",
                source="rbi_beware.pdf",
                source_url="https://www.rbi.org.in/commonman/Upload/english/Content/PDFs/English%20BEAWARE.pdf",
                page_number=6,
                similarity_score=0.56,
            )
        ]
        if grounding == "grounded"
        else [],
        cited_chunk_ids=["rbi_beware_p006_c000_2222bbbb"] if grounding == "grounded" else [],
        invalid_citations_dropped=[],
        grounding_status=grounding,
        retrieved_count=retrieved,
        model_used="gemini-3.5-flash-lite" if success else None,
        error=error,
    )


@pytest.fixture(autouse=True)
def _reset_state():
    rag_router._RAG_RATE_BUCKET.clear()
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()
    rag_router._RAG_RATE_BUCKET.clear()


@pytest.fixture
def client():
    return TestClient(app)


def test_rag_health_endpoint_no_gemini_call(client):
    with patch("app.routers.rag.verify_database_connection") as mock_db:
        mock_db.return_value = {"connected": True, "pgvector_enabled": True, "pgvector_version": "0.8.2"}
        resp = client.get("/api/v1/rag/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["rag_db_connected"] is True
    assert body["pgvector_enabled"] is True
    assert "gemini_model" in body


def test_rag_status_requires_admin(client):
    resp = client.get("/api/v1/rag/status")
    assert resp.status_code in (401, 403)


def test_rag_status_admin_allowed(client):
    app.dependency_overrides[get_current_admin_user] = lambda: SimpleNamespace(id=1, role="ADMIN", email="admin@test.com")
    with (
        patch("app.routers.rag.verify_database_connection") as mock_conn,
        patch("app.routers.rag.validate_vector_table") as mock_table,
        patch("app.routers.rag.get_document_count", return_value=110),
    ):
        mock_conn.return_value = {"connected": True, "pgvector_enabled": True, "pgvector_version": "0.8.2"}
        mock_table.return_value = {
            "table": "public.rag_documents",
            "rls_enabled": True,
            "rls_forced": False,
        }
        resp = client.get("/api/v1/rag/status")

    assert resp.status_code == 200
    data = resp.json()
    assert data["total_documents"] == 110
    assert data["rls_enabled"] is True
    assert data["embedding_dimension"] == 384


def test_explain_phishing_email_sms_url_and_legitimate(client):
    cases = [
        ("email", "URGENT: Verify bank account at http://fake.example", "Phishing / Scam Email", 94.0),
        ("sms", "KYC expired! Tap http://bit.ly/fakekyc", "Phishing / Scam SMS", 88.0),
        ("url", "http://paypal-login-check.example", "Phishing / Malicious URL", 91.0),
        ("email", "Hi team, standup is at 10 AM tomorrow.", "Safe / Legitimate Email", 5.0),
    ]

    for ctype, text_val, cls_label, risk_pct in cases:
        with (
            patch("app.routers.rag.detect_unified", return_value={"classification": cls_label, "risk_percentage": risk_pct}),
            patch(
                "app.routers.rag.generate_threat_explanation",
                return_value=_sample_response(content_type=ctype, label=cls_label, score=risk_pct / 100.0),
            ) as mock_gen,
        ):
            resp = client.post(
                "/api/v1/rag/explain",
                json={"content": text_val, "content_type": ctype, "detection_method": "ml"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["detection_label"] == cls_label
        assert body["confidence_score"] == round(risk_pct / 100.0, 4)
        mock_gen.assert_called_once()


def test_explain_invalid_requests_rejected(client):
    assert client.post("/api/v1/rag/explain", json={"content": "   ", "content_type": "email"}).status_code == 422
    assert client.post("/api/v1/rag/explain", json={"content": "hello", "content_type": "invalid"}).status_code == 422
    assert client.post("/api/v1/rag/explain", json={}).status_code == 422
    # DL only supports email
    resp_dl_sms = client.post(
        "/api/v1/rag/explain",
        json={"content": "test sms", "content_type": "sms", "detection_method": "dl"},
    )
    assert resp_dl_sms.status_code == 400


def test_explain_gemini_failure_and_empty_retrieval_preserve_prediction(client):
    with (
        patch("app.routers.rag.detect_unified", return_value={"classification": "Phishing / Scam Email", "risk_percentage": 92.0}),
        patch(
            "app.routers.rag.generate_threat_explanation",
            return_value=_sample_response(
                label="Phishing / Scam Email",
                score=0.92,
                success=False,
                grounding="unavailable",
                retrieved=0,
                error="RuntimeError: Gemini API rate limit or quota exceeded.",
            ),
        ),
    ):
        resp = client.post(
            "/api/v1/rag/explain",
            json={"content": "Verify account immediately.", "content_type": "email"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is False
    assert body["detection_label"] == "Phishing / Scam Email"
    assert body["confidence_score"] == 0.92
    assert body["grounding_status"] == "unavailable"


def test_explain_supabase_failure_graceful(client):
    with patch("app.routers.rag.verify_database_connection", side_effect=RuntimeError("db down")):
        health = client.get("/api/v1/rag/health")
    assert health.status_code == 200
    assert health.json()["status"] == "degraded"
    assert health.json()["rag_db_connected"] is False


def test_guest_rate_limit_enforced(client):
    with (
        patch("app.routers.rag.detect_unified", return_value={"classification": "Safe", "risk_percentage": 5.0}),
        patch("app.routers.rag.generate_threat_explanation", return_value=_sample_response(label="Safe", score=0.05)),
    ):
        for _ in range(rag_router._GUEST_RATE_LIMIT):
            r = client.post("/api/v1/rag/explain", json={"content": "hello", "content_type": "email"})
            assert r.status_code == 200
        blocked = client.post("/api/v1/rag/explain", json={"content": "hello", "content_type": "email"})
        assert blocked.status_code == 429


def test_scan_id_requires_auth_and_ownership(client):
    # Guest trying to access scan_id -> 401
    guest_resp = client.post("/api/v1/rag/explain", json={"scan_id": 99})
    assert guest_resp.status_code == 401

    # Authenticated user trying to access someone else's scan_id -> 404
    class _EmptyQuery:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return None

    class _FakeDB:
        def query(self, _model):
            return _EmptyQuery()

    app.dependency_overrides[get_optional_current_user] = lambda: SimpleNamespace(id=7, role="USER")
    app.dependency_overrides[get_db] = lambda: _FakeDB()
    unauth_scan = client.post("/api/v1/rag/explain", json={"scan_id": 99})
    assert unauth_scan.status_code == 404


def test_existing_detect_endpoint_regression(client):
    class _FakeDB:
        def add(self, obj):
            pass

        def commit(self):
            pass

        def refresh(self, obj):
            pass

        def rollback(self):
            pass

    app.dependency_overrides[get_db] = lambda: _FakeDB()
    with patch(
        "app.main.detect_unified",
        return_value={
            "predicted_label": 1,
            "classification": "Phishing / Scam URL",
            "score": 0.96,
            "score_type": "probability",
            "risk_percentage": 96.0,
            "is_phishing": True,
            "is_spam": None,
        },
    ):
        resp = client.post(
            "/api/v1/detect",
            json={"content": "http://evil-login.example", "content_type": "url"},
        )
    assert resp.status_code == 200
    assert resp.json()["classification"] == "Phishing / Scam URL"
    assert resp.json()["risk_percentage"] == 96.0
