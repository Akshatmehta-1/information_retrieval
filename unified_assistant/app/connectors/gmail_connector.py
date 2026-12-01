"""Read-only Gmail OAuth 2.0 connector and message/thread/attachment retriever."""

from __future__ import annotations

import base64
import email.utils
import html
import json
import logging
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.database.db import DatabaseManager
from app.security.credential_store import CredentialStore
from app.services.attachment_extractor import extract_attachment_text

logger = logging.getLogger("unified_assistant.gmail")

GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
READONLY_SCOPES = (GMAIL_READONLY_SCOPE,)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class GmailMessageRecord:
    """Normalized Gmail message with optional thread and attachment text."""

    message_id: str
    thread_id: str
    sender: str
    recipient: str
    subject: str
    timestamp: str
    body_text: str
    attachment_summaries: list[dict[str, str]] = field(default_factory=list)


def build_gmail_query(
    sender: str | None = None,
    topic: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> str:
    """Build a read-only Gmail search query string."""
    parts: list[str] = []
    if sender and sender.strip():
        parts.append(f"from:{sender.strip()}")
    if topic and topic.strip():
        clean_topic = topic.strip().replace('"', "")
        parts.append(f'"{clean_topic}"' if " " in clean_topic else clean_topic)
    if date_from and date_from.strip():
        parts.append(f"after:{date_from.strip().replace('-', '/')}")
    if date_to and date_to.strip():
        parts.append(f"before:{date_to.strip().replace('-', '/')}")
    return " ".join(parts)


def _decode_b64url(data: str) -> str:
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace")


def _extract_body_from_payload(payload: dict[str, Any]) -> str:
    """Recursively extract plain text (or stripped HTML) from a Gmail message payload."""
    mime_type = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data", "")

    if mime_type == "text/plain" and body_data:
        return _decode_b64url(body_data).strip()

    for part in payload.get("parts", []) or []:
        text = _extract_body_from_payload(part)
        if text:
            return text

    if mime_type == "text/html" and body_data:
        raw_html = _decode_b64url(body_data)
        return html.unescape(_HTML_TAG_RE.sub(" ", raw_html)).strip()

    return ""


def _normalize_email_date(raw_date: str) -> str:
    """Convert RFC 2822 Gmail Date header to ISO-8601 string for SQLite date filtering."""
    if not raw_date:
        return ""
    try:
        dt = email.utils.parsedate_to_datetime(raw_date)
        return dt.isoformat()
    except Exception:
        return raw_date


def _header_map(headers: list[dict[str, str]] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in headers or []:
        name = item.get("name", "").lower()
        if name:
            result[name] = item.get("value", "")
    return result


class GmailConnector:
    """Read-only Gmail connector backed by Google OAuth 2.0 and CredentialStore."""

    TOKEN_KEY = "gmail_oauth_token"

    def __init__(
        self,
        db: DatabaseManager,
        credential_store: CredentialStore | None = None,
        profile_id: str = "default",
        service: Any | None = None,
    ) -> None:
        self.db = db
        self.credentials_store = credential_store or CredentialStore()
        self.profile_id = profile_id
        self._service = service

    def is_connected(self) -> bool:
        """Return True if a stored OAuth token exists."""
        return bool(self.credentials_store.get_secret(self.TOKEN_KEY))

    def authorize_desktop(
        self,
        client_secret_path: Path,
        redirect_port: int = 0,
        scopes: tuple[str, ...] = READONLY_SCOPES,
    ) -> str:
        """Run Google OAuth 2.0 desktop installed-app flow with strictly read-only scope."""
        if tuple(scopes) != READONLY_SCOPES:
            raise ValueError("Only read-only Gmail scope is permitted.")
        if not client_secret_path.exists():
            raise FileNotFoundError(f"Gmail client_secret.json not found: {client_secret_path}")

        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path), list(READONLY_SCOPES))
        creds = flow.run_local_server(port=redirect_port)
        token_ref = self.credentials_store.save_secret(self.TOKEN_KEY, creds.to_json())
        self._save_connection("connected", token_ref)
        self._service = None
        return token_ref

    def disconnect(self) -> None:
        """Remove stored OAuth token and mark Gmail disconnected."""
        self.credentials_store.delete_secret(self.TOKEN_KEY)
        self._save_connection("disconnected", "")
        self._service = None

    def _save_connection(self, status: str, token_ref: str, account_identifier: str = "me") -> None:
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO connections (profile_id, provider, account_identifier, status, token_reference)
                VALUES (?, 'gmail', ?, ?, ?)
                ON CONFLICT(profile_id, provider, account_identifier) DO UPDATE SET
                    status = excluded.status,
                    token_reference = excluded.token_reference,
                    updated_at = datetime('now')
                """,
                (self.profile_id, account_identifier, status, token_ref),
            )

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service

        raw_token = self.credentials_store.get_secret(self.TOKEN_KEY)
        if not raw_token:
            raise RuntimeError("Gmail is not connected. Add credentials and authorize in Phase 11.")

        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_info(json.loads(raw_token), list(READONLY_SCOPES))
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            self.credentials_store.save_secret(self.TOKEN_KEY, creds.to_json())

        self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._service

    def search_messages(
        self,
        query: str,
        max_results: int = 15,
        fetch_attachments: bool = True,
    ) -> list[GmailMessageRecord]:
        """Search Gmail messages, index them in SQLite + FTS5, and return normalized records."""
        service = self._get_service()
        list_resp = service.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
        message_refs = list_resp.get("messages", []) or []

        records: list[GmailMessageRecord] = []
        for ref in message_refs:
            msg_id = ref["id"]
            msg = service.users().messages().get(userId="me", id=msg_id, format="full").execute()
            payload = msg.get("payload", {})
            headers = _header_map(payload.get("headers"))
            sender = headers.get("from", "")
            recipient = headers.get("to", "")
            subject = headers.get("subject", "(No Subject)")
            timestamp = _normalize_email_date(headers.get("date", ""))
            thread_id = msg.get("threadId", msg_id)
            body_text = _extract_body_from_payload(payload) or msg.get("snippet", "")

            attachment_summaries: list[dict[str, str]] = []
            if fetch_attachments:
                attachment_summaries = self._process_attachments(service, msg_id, payload)

            combined_body = body_text
            for att in attachment_summaries:
                if att.get("extracted_text"):
                    combined_body += f"\n\n[Attachment: {att['file_name']}]\n{att['extracted_text']}"

            item_id = self.db.upsert_source_item(
                source="gmail",
                external_id=msg_id,
                sender=sender,
                recipient=recipient,
                subject=subject,
                body_text=combined_body.strip(),
                timestamp=timestamp,
                source_url_or_path=f"gmail://thread/{thread_id}/message/{msg_id}",
                profile_id=self.profile_id,
            )

            self._save_attachment_rows(item_id, attachment_summaries)
            records.append(
                GmailMessageRecord(
                    message_id=msg_id,
                    thread_id=thread_id,
                    sender=sender,
                    recipient=recipient,
                    subject=subject,
                    timestamp=timestamp,
                    body_text=body_text,
                    attachment_summaries=attachment_summaries,
                )
            )
        return records

    def get_thread_context(self, thread_id: str) -> list[dict[str, str]]:
        """Fetch all messages in a Gmail thread for conversation context."""
        service = self._get_service()
        thread = service.users().threads().get(userId="me", id=thread_id, format="full").execute()
        output: list[dict[str, str]] = []
        for msg in thread.get("messages", []) or []:
            payload = msg.get("payload", {})
            headers = _header_map(payload.get("headers"))
            output.append(
                {
                    "message_id": msg.get("id", ""),
                    "sender": headers.get("from", ""),
                    "date": headers.get("date", ""),
                    "subject": headers.get("subject", ""),
                    "body": _extract_body_from_payload(payload) or msg.get("snippet", ""),
                }
            )
        return output

    def _process_attachments(
        self, service: Any, msg_id: str, payload: dict[str, Any]
    ) -> list[dict[str, str]]:
        results: list[dict[str, str]] = []
        parts = list(payload.get("parts", []) or [])
        while parts:
            part = parts.pop(0)
            if part.get("parts"):
                parts.extend(part["parts"])
            filename = part.get("filename", "")
            body = part.get("body", {})
            att_id = body.get("attachmentId")
            if not filename or not att_id:
                continue

            att_resp = (
                service.users()
                .messages()
                .attachments()
                .get(userId="me", messageId=msg_id, id=att_id)
                .execute()
            )
            raw_b64 = att_resp.get("data", "")
            padded = raw_b64 + "=" * (-len(raw_b64) % 4)
            raw_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))

            with tempfile.TemporaryDirectory() as tmp_dir:
                temp_path = Path(tmp_dir) / Path(filename).name
                temp_path.write_bytes(raw_bytes)
                extracted = extract_attachment_text(temp_path)

            results.append(
                {
                    "file_name": Path(filename).name,
                    "mime_type": part.get("mimeType", ""),
                    "status": extracted.status,
                    "extracted_text": extracted.extracted_text,
                    "message": extracted.message,
                }
            )
        return results

    def _save_attachment_rows(self, source_item_id: int, summaries: list[dict[str, str]]) -> None:
        if not summaries:
            return
        with self.db.connection() as conn:
            conn.execute("DELETE FROM attachments WHERE source_item_id = ?", (source_item_id,))
            for att in summaries:
                conn.execute(
                    """
                    INSERT INTO attachments (source_item_id, file_name, mime_type, extracted_text, status)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        source_item_id,
                        att["file_name"],
                        att["mime_type"],
                        att["extracted_text"],
                        att["status"],
                    ),
                )
