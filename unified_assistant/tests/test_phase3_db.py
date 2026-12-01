"""Phase 3 tests: SQLite schema initialization, FTS5 keyword search, and SQL filters."""

from pathlib import Path

from app.database.db import DatabaseManager, build_fts_query


def test_schema_initializes_all_tables(tmp_path: Path) -> None:
    """All core tables and search_fts virtual table must be created."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()

    with db.connection() as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        ).fetchall()
        names = {r["name"] for r in rows}

    expected = {
        "schema_migrations",
        "connections",
        "people",
        "source_items",
        "attachments",
        "excel_files",
        "excel_records",
        "search_history",
        "sync_state",
        "search_fts",
    }
    assert expected <= names


def test_fts5_search_by_keyword_sender_and_date(tmp_path: Path) -> None:
    """Inserted source items can be filtered by exact keyword, sender, and date range."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()

    rahul_id = db.upsert_person(
        display_name="Rahul Sharma",
        primary_email="rahul@company.com",
        verified=True,
    )

    db.upsert_source_item(
        source="gmail",
        external_id="msg-101",
        person_id=rahul_id,
        sender="rahul@company.com",
        recipient="me@company.com",
        subject="Tracker project Q4 update",
        body_text="Attached is the updated Tracker milestone schedule.",
        timestamp="2026-10-15T10:30:00",
        source_url_or_path="gmail://msg-101",
    )
    db.upsert_source_item(
        source="gmail",
        external_id="msg-102",
        sender="anita@company.com",
        recipient="me@company.com",
        subject="Office lunch",
        body_text="Lunch is at 1 PM today.",
        timestamp="2026-11-01T12:00:00",
        source_url_or_path="gmail://msg-102",
    )

    # Keyword + sender + date filter
    results = db.search_fts(
        keyword_query="Tracker",
        sender="rahul@company.com",
        date_from="2026-10-01",
        date_to="2026-10-31",
    )
    assert len(results) == 1
    assert results[0]["title_or_sheet"] == "Tracker project Q4 update"

    # Date range exclusion
    empty = db.search_fts(
        keyword_query="Tracker",
        date_from="2026-11-01",
    )
    assert empty == []


def test_fts_query_sanitization_handles_punctuation() -> None:
    """Punctuation in natural-language questions must not break FTS5 syntax."""
    expr = build_fts_query("What did Rahul share about Tracker?")
    assert expr == '"What" AND "did" AND "Rahul" AND "share" AND "about" AND "Tracker"'
