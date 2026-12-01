"""MVP acceptance tests: no vector DB, read-only enforcement, privacy isolation, and data-clear."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.backend.api import create_app
from app.config.settings import BASE_DIR, Settings
from app.database.db import DatabaseManager


def test_no_semantic_or_vector_database_dependencies() -> None:
    """MVP must not depend on any vector database or embedding library."""
    req_text = (BASE_DIR / "requirements.txt").read_text(encoding="utf-8").lower()
    forbidden = ("chromadb", "pinecone", "faiss", "sentence-transformers", "langchain", "langgraph")
    for pkg in forbidden:
        assert pkg not in req_text


def test_privacy_isolation_between_local_profiles(tmp_path: Path) -> None:
    """One local profile cannot retrieve another profile's indexed records."""
    db = DatabaseManager(tmp_path / "iso.db")
    db.initialize()

    db.upsert_source_item(
        source="gmail",
        external_id="m-a",
        sender="alice@company.com",
        recipient="user_a@company.com",
        subject="Secret Project A",
        body_text="Confidential tracker budget for User A.",
        timestamp="2026-11-01T10:00:00",
        source_url_or_path="gmail://m-a",
        profile_id="user_a",
    )

    assert len(db.search_fts("Confidential", profile_id="user_a")) == 1
    assert db.search_fts("Confidential", profile_id="user_b") == []


def test_gmail_connect_requires_client_secret_and_clear_data_works(tmp_path: Path) -> None:
    """Missing Gmail client_secret returns 400; clear-data removes local indexed records."""
    db_path = tmp_path / "app.db"
    client = TestClient(create_app(Settings(db_path=db_path)))

    resp = client.post("/gmail/connect")
    assert resp.status_code == 400

    db = DatabaseManager(db_path)
    db.upsert_source_item(
        source="gmail",
        external_id="m-1",
        sender="a@b.com",
        recipient="c@d.com",
        subject="Test",
        body_text="Sample body",
        timestamp="2026-11-01T00:00:00",
        source_url_or_path="gmail://m-1",
    )
    assert len(db.search_fts("Sample")) == 1

    clear_resp = client.post("/privacy/clear-data")
    assert clear_resp.status_code == 200
    assert db.search_fts("Sample") == []
