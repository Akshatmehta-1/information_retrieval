"""Official Meta WhatsApp Business Cloud API / Coexistence incoming-only connector."""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import datetime, timezone
from typing import Any

from app.database.db import DatabaseManager

logger = logging.getLogger("unified_assistant.whatsapp")


def verify_webhook_challenge(
    mode: str | None,
    token: str | None,
    challenge: str | None,
    expected_token: str,
) -> str:
    """Validate Meta GET webhook verification challenge."""
    if not expected_token:
        raise PermissionError("WhatsApp verify token is not configured.")
    if mode == "subscribe" and token and hmac.compare_digest(token, expected_token):
        return challenge or ""
    raise PermissionError("Invalid WhatsApp webhook verification token.")


def verify_meta_signature(
    raw_body: bytes,
    signature_header: str | None,
    app_secret: str,
) -> bool:
    """Verify Meta X-Hub-Signature-256 HMAC-SHA256 header."""
    if not app_secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


class WhatsAppConnector:
    """Ingests incoming WhatsApp Business messages only (excludes owner-sent messages)."""

    def __init__(
        self,
        db: DatabaseManager,
        own_phone_number: str = "",
        profile_id: str = "default",
    ) -> None:
        self.db = db
        self.own_phone_number = own_phone_number.strip()
        self.profile_id = profile_id

    def ingest_webhook_payload(self, payload: dict[str, Any]) -> int:
        """Process official Meta webhook payload and store incoming messages only."""
        ingested = 0
        for entry in payload.get("entry", []) or []:
            for change in entry.get("changes", []) or []:
                field = change.get("field", "messages")
                # Explicitly ignore Coexistence SMB message echoes (owner-sent messages)
                if field != "messages":
                    continue
                value = change.get("value", {}) or {}
                metadata = value.get("metadata", {}) or {}
                display_phone = str(metadata.get("display_phone_number", "")).strip()

                contact_names: dict[str, str] = {}
                for contact in value.get("contacts", []) or []:
                    wa_id = str(contact.get("wa_id", "")).strip()
                    name = str((contact.get("profile") or {}).get("name", "")).strip()
                    if wa_id and name:
                        contact_names[wa_id] = name

                for msg in value.get("messages", []) or []:
                    sender = str(msg.get("from", "")).strip()
                    msg_id = str(msg.get("id", "")).strip()
                    if not sender or not msg_id:
                        continue
                    # Exclude messages sent by the account owner
                    if sender in {self.own_phone_number, display_phone} and sender:
                        continue

                    msg_type = str(msg.get("type", "text"))
                    if msg_type == "text":
                        body_text = str((msg.get("text") or {}).get("body", "")).strip()
                    else:
                        caption = str((msg.get(msg_type) or {}).get("caption", "")).strip()
                        body_text = caption or f"[Unsupported WhatsApp media type: {msg_type}]"

                    ts_raw = msg.get("timestamp", "")
                    timestamp = self._format_timestamp(ts_raw)
                    sender_label = (
                        f"{contact_names[sender]} ({sender})"
                        if sender in contact_names
                        else sender
                    )

                    self.db.upsert_source_item(
                        source="whatsapp",
                        external_id=msg_id,
                        sender=sender_label,
                        recipient=display_phone or "me",
                        subject=f"WhatsApp from {sender_label}",
                        body_text=body_text,
                        timestamp=timestamp,
                        source_url_or_path=f"whatsapp://{sender}/{msg_id}",
                        profile_id=self.profile_id,
                    )
                    ingested += 1
        return ingested

    @staticmethod
    def _format_timestamp(raw_ts: Any) -> str:
        try:
            epoch = int(str(raw_ts))
            return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()
        except Exception:
            return str(raw_ts or "")
