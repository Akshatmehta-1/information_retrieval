"""Phase 10 tests: WhatsApp Business webhook challenge, signature verification, and incoming-only ingestion."""

import hashlib
import hmac
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.backend.api import create_app
from app.config.settings import Settings
from app.connectors.whatsapp_connector import (
    WhatsAppConnector,
    verify_meta_signature,
    verify_webhook_challenge,
)
from app.database.db import DatabaseManager


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def test_whatsapp_challenge_and_hmac_signature() -> None:
    """Meta webhook challenge and HMAC-SHA256 signatures validate strictly."""
    assert verify_webhook_challenge("subscribe", "tok-1", "12345", "tok-1") == "12345"

    body = b'{"object":"whatsapp_business_account"}'
    sig = _sign(body, "app-secret")
    assert verify_meta_signature(body, sig, "app-secret") is True
    assert verify_meta_signature(body, "sha256=bad", "app-secret") is False


def test_whatsapp_ingests_incoming_and_excludes_owner_messages(tmp_path: Path) -> None:
    """Incoming messages are indexed in FTS5; owner-sent echoes and statuses are excluded."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    wa = WhatsAppConnector(db, own_phone_number="919999900000")

    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"display_phone_number": "919999900000"},
                            "contacts": [{"wa_id": "919876500001", "profile": {"name": "Rahul"}}],
                            "messages": [
                                {
                                    "id": "wamid.1",
                                    "from": "919876500001",
                                    "timestamp": "1764000000",
                                    "type": "text",
                                    "text": {"body": "Tracker deadline moved to Friday."},
                                },
                                {
                                    "id": "wamid.owner",
                                    "from": "919999900000",
                                    "timestamp": "1764000010",
                                    "type": "text",
                                    "text": {"body": "Owner outgoing message should be excluded."},
                                },
                            ],
                        },
                    },
                    {
                        "field": "smb_message_echoes",
                        "value": {
                            "messages": [
                                {
                                    "id": "wamid.echo",
                                    "from": "919876500001",
                                    "text": {"body": "Owner echo should be excluded."},
                                }
                            ]
                        },
                    },
                ]
            }
        ]
    }

    count = wa.ingest_webhook_payload(payload)
    assert count == 1

    hits = db.search_fts("Tracker", source="whatsapp")
    assert len(hits) == 1
    assert "Friday" in hits[0]["body"]
    assert db.search_fts("excluded", source="whatsapp") == []


def test_whatsapp_endpoint_respects_disabled_feasibility_gate(tmp_path: Path) -> None:
    """Disabled WhatsApp returns documented 503 limitation; enabled verifies signature."""
    disabled_client = TestClient(
        create_app(Settings(db_path=tmp_path / "d.db", whatsapp_enabled=False))
    )
    resp = disabled_client.post("/webhooks/whatsapp", json={"entry": []})
    assert resp.status_code == 503

    enabled_client = TestClient(
        create_app(
            Settings(
                db_path=tmp_path / "e.db",
                whatsapp_enabled=True,
                whatsapp_verify_token="verify-123",
                whatsapp_app_secret="sec-123",
            )
        )
    )
    verify_resp = enabled_client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "verify-123", "hub.challenge": "999"},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.text == "999"

    payload_bytes = json.dumps({"entry": []}).encode("utf-8")
    bad_post = enabled_client.post(
        "/webhooks/whatsapp",
        content=payload_bytes,
        headers={"X-Hub-Signature-256": "sha256=invalid"},
    )
    assert bad_post.status_code == 403

    good_post = enabled_client.post(
        "/webhooks/whatsapp",
        content=payload_bytes,
        headers={"X-Hub-Signature-256": _sign(payload_bytes, "sec-123")},
    )
    assert good_post.status_code == 200
