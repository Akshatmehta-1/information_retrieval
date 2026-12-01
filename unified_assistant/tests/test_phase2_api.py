"""Phase 2 tests: FastAPI health, status, and chat round-trip endpoints."""

from fastapi.testclient import TestClient

from app.backend.api import create_app
from app.config.settings import Settings


def test_health_endpoint() -> None:
    """GET /health returns 200 OK with read-only mode enforced."""
    client = TestClient(create_app(Settings()))
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["read_only_mode"] is True


def test_status_endpoint_handles_missing_credentials_gracefully() -> None:
    """GET /status reports unconfigured sources cleanly without crashing."""
    client = TestClient(create_app(Settings()))
    resp = client.get("/status")
    assert resp.status_code == 200
    names = {item["name"] for item in resp.json()["sources"]}
    assert {"Gmail", "Local Excel", "WhatsApp Business", "Gemini AI"} <= names


def test_chat_endpoint_round_trip() -> None:
    """POST /chat runs orchestrator cleanly and rejects empty queries."""
    client = TestClient(create_app(Settings()))
    resp = client.post("/chat", json={"query": "What has Rahul shared about Tracker?"})
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body["answer"], str) and len(body["answer"]) > 0
    assert body["read_only"] is True

    empty_resp = client.post("/chat", json={"query": ""})
    assert empty_resp.status_code == 422
