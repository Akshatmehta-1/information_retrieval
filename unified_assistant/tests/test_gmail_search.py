"""Phase 5 tests: CredentialStore, attachment extraction, and mocked Gmail connector."""

import base64
from pathlib import Path
from typing import Any

import docx
import fitz
import openpyxl
import pytest

from app.connectors.gmail_connector import GMAIL_READONLY_SCOPE, GmailConnector, build_gmail_query
from app.database.db import DatabaseManager
from app.security.credential_store import CredentialStore, InMemorySecretBackend
from app.services.attachment_extractor import extract_attachment_text


def _b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _b64url_bytes(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


class _FakeCall:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def execute(self) -> dict[str, Any]:
        return self._payload


class _FakeAttachmentsResource:
    def __init__(self, attachment_bytes: dict[str, bytes]) -> None:
        self._attachment_bytes = attachment_bytes

    def get(self, userId: str, messageId: str, id: str) -> _FakeCall:
        return _FakeCall({"data": _b64url_bytes(self._attachment_bytes[id])})


class _FakeMessagesResource:
    def __init__(self, messages: dict[str, dict[str, Any]], attachment_bytes: dict[str, bytes]) -> None:
        self._messages = messages
        self._attachments = _FakeAttachmentsResource(attachment_bytes)

    def list(self, userId: str, q: str, maxResults: int = 15) -> _FakeCall:
        return _FakeCall({"messages": [{"id": mid, "threadId": m["threadId"]} for mid, m in self._messages.items()]})

    def get(self, userId: str, id: str, format: str = "full") -> _FakeCall:
        return _FakeCall(self._messages[id])

    def attachments(self) -> _FakeAttachmentsResource:
        return self._attachments


class _FakeUsersResource:
    def __init__(self, messages: dict[str, dict[str, Any]], attachment_bytes: dict[str, bytes]) -> None:
        self._messages = _FakeMessagesResource(messages, attachment_bytes)

    def messages(self) -> _FakeMessagesResource:
        return self._messages


class _FakeGmailService:
    def __init__(self, messages: dict[str, dict[str, Any]], attachment_bytes: dict[str, bytes]) -> None:
        self._users = _FakeUsersResource(messages, attachment_bytes)

    def users(self) -> _FakeUsersResource:
        return self._users


def test_credential_store_round_trip() -> None:
    """Secrets are protected and retrieved without leaving plaintext in SQLite."""
    store = CredentialStore(backend=InMemorySecretBackend())
    ref = store.save_secret("gmail_oauth_token", '{"token": "secret-abc"}')
    assert ref.startswith("keyring://")
    assert store.get_secret("gmail_oauth_token") == '{"token": "secret-abc"}'
    store.delete_secret("gmail_oauth_token")
    assert store.get_secret("gmail_oauth_token") is None


def test_attachment_extractor_supports_pdf_docx_xlsx_csv_txt_and_flags_unsupported(tmp_path: Path) -> None:
    """Supported attachments extract text; unsupported formats return unsupported status."""
    pdf_path = tmp_path / "report.pdf"
    pdf_doc = fitz.open()
    page = pdf_doc.new_page()
    page.insert_text((72, 72), "Tracker PDF milestone Q4")
    pdf_doc.save(pdf_path)
    pdf_doc.close()

    docx_path = tmp_path / "notes.docx"
    d = docx.Document()
    d.add_paragraph("Tracker DOCX summary")
    d.save(docx_path)

    xlsx_path = tmp_path / "sheet.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["Task", "Owner"])
    wb.active.append(["Tracker", "Rahul"])
    wb.save(xlsx_path)
    wb.close()

    csv_path = tmp_path / "data.csv"
    csv_path.write_text("item,status\ntracker,done\n", encoding="utf-8")

    txt_path = tmp_path / "readme.txt"
    txt_path.write_text("Plain text tracker update", encoding="utf-8")

    png_path = tmp_path / "image.png"
    png_path.write_bytes(b"\x89PNG\r\n\x1a\n")

    assert "Tracker PDF milestone Q4" in extract_attachment_text(pdf_path).extracted_text
    assert "Tracker DOCX summary" in extract_attachment_text(docx_path).extracted_text
    assert "Rahul" in extract_attachment_text(xlsx_path).extracted_text
    assert "tracker" in extract_attachment_text(csv_path).extracted_text
    assert "Plain text tracker update" in extract_attachment_text(txt_path).extracted_text

    unsupported = extract_attachment_text(png_path)
    assert unsupported.status == "unsupported"
    assert unsupported.extracted_text == ""


def test_build_gmail_query_and_readonly_scope_enforcement(tmp_path: Path) -> None:
    """Query builder formats Gmail syntax and connector rejects write scopes."""
    q = build_gmail_query(
        sender="rahul@company.com",
        topic="Tracker project",
        date_from="2026-10-01",
        date_to="2026-11-01",
    )
    assert q == 'from:rahul@company.com "Tracker project" after:2026/10/01 before:2026/11/01'

    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    connector = GmailConnector(db, credential_store=CredentialStore(backend=InMemorySecretBackend()))
    with pytest.raises(ValueError, match="read-only"):
        connector.authorize_desktop(
            tmp_path / "missing.json",
            scopes=(GMAIL_READONLY_SCOPE, "https://www.googleapis.com/auth/gmail.send"),
        )


def test_mocked_gmail_search_indexes_messages_and_attachments(tmp_path: Path) -> None:
    """Mocked Gmail messages and attachments are indexed into SQLite + FTS5."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()

    fake_messages = {
        "m-1": {
            "id": "m-1",
            "threadId": "t-1",
            "payload": {
                "mimeType": "multipart/mixed",
                "headers": [
                    {"name": "From", "value": "rahul@company.com"},
                    {"name": "To", "value": "me@company.com"},
                    {"name": "Subject", "value": "Tracker Budget"},
                    {"name": "Date", "value": "2026-10-20T09:00:00Z"},
                ],
                "parts": [
                    {"mimeType": "text/plain", "body": {"data": _b64url("Please review the attached notes.")}},
                    {
                        "filename": "notes.txt",
                        "mimeType": "text/plain",
                        "body": {"attachmentId": "att-1"},
                    },
                ],
            },
        }
    }
    fake_attachments = {"att-1": b"Tracker budget approved for Q4."}

    connector = GmailConnector(
        db=db,
        credential_store=CredentialStore(backend=InMemorySecretBackend()),
        service=_FakeGmailService(fake_messages, fake_attachments),
    )
    results = connector.search_messages("from:rahul@company.com Tracker")
    assert len(results) == 1
    assert results[0].subject == "Tracker Budget"
    assert results[0].attachment_summaries[0]["status"] == "extracted"

    # Verify attachment text is searchable via FTS5
    fts_hits = db.search_fts("approved", source="gmail")
    assert len(fts_hits) == 1
    assert fts_hits[0]["sender"] == "rahul@company.com"
