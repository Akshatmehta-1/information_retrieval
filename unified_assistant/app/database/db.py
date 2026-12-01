"""SQLite + FTS5 database manager with parameterized queries."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
_TOKEN_RE = re.compile(r"[A-Za-z0-9_@.\-]+")


def build_fts_query(raw_query: str, operator: str = "AND") -> str:
    """Convert raw user text into a safe FTS5 MATCH expression."""
    tokens = _TOKEN_RE.findall(raw_query.strip())
    if not tokens:
        return ""
    op = " OR " if operator.upper() == "OR" else " AND "
    quoted = [f'"{tok.replace(chr(34), "")}"' for tok in tokens]
    return op.join(quoted)


class DatabaseManager:
    """Manages SQLite connections, schema initialization, and FTS5 keyword queries."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a configured SQLite connection with foreign keys enabled."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create tables and FTS5 virtual table if not already present."""
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self.connection() as conn:
            conn.executescript(schema_sql)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)",
                ("001_initial",),
            )

    def upsert_person(
        self,
        display_name: str,
        primary_email: str = "",
        phone_number: str = "",
        aliases: list[str] | None = None,
        verified: bool = False,
        profile_id: str = "default",
    ) -> int:
        """Insert a canonical person record and return its ID."""
        aliases_json = json.dumps(aliases or [])
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO people (profile_id, display_name, primary_email, phone_number, aliases, verified)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (profile_id, display_name, primary_email, phone_number, aliases_json, int(verified)),
            )
            return int(cur.lastrowid)

    def upsert_source_item(
        self,
        source: str,
        external_id: str,
        sender: str,
        recipient: str,
        subject: str,
        body_text: str,
        timestamp: str,
        source_url_or_path: str,
        person_id: int | None = None,
        profile_id: str = "default",
    ) -> int:
        """Insert or update a source_item and refresh its FTS5 index row."""
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO source_items (
                    profile_id, source, external_id, person_id, sender,
                    recipient, subject, body_text, timestamp, source_url_or_path
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_id, source, external_id) DO UPDATE SET
                    person_id = excluded.person_id,
                    sender = excluded.sender,
                    recipient = excluded.recipient,
                    subject = excluded.subject,
                    body_text = excluded.body_text,
                    timestamp = excluded.timestamp,
                    source_url_or_path = excluded.source_url_or_path
                """,
                (
                    profile_id,
                    source,
                    external_id,
                    person_id,
                    sender,
                    recipient,
                    subject,
                    body_text,
                    timestamp,
                    source_url_or_path,
                ),
            )
            row = conn.execute(
                "SELECT id FROM source_items WHERE profile_id = ? AND source = ? AND external_id = ?",
                (profile_id, source, external_id),
            ).fetchone()
            item_id = int(row["id"])

            conn.execute(
                "DELETE FROM search_fts WHERE record_type = 'source_item' AND record_id = ?",
                (item_id,),
            )
            conn.execute(
                """
                INSERT INTO search_fts (
                    record_type, record_id, profile_id, source, timestamp, title_or_sheet, body, sender
                )
                VALUES ('source_item', ?, ?, ?, ?, ?, ?, ?)
                """,
                (item_id, profile_id, source, timestamp, subject, body_text, sender),
            )
            return item_id

    def insert_excel_record(
        self,
        excel_file_id: int,
        sheet_name: str,
        row_number: int,
        searchable_text: str,
        structured_values: dict[str, Any],
        timestamp: str = "",
        profile_id: str = "default",
    ) -> int:
        """Insert a structured Excel row and index it in FTS5."""
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO excel_records (
                    profile_id, excel_file_id, sheet_name, row_number, searchable_text, structured_values
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    excel_file_id,
                    sheet_name,
                    row_number,
                    searchable_text,
                    json.dumps(structured_values),
                ),
            )
            rec_id = int(cur.lastrowid)
            conn.execute(
                """
                INSERT INTO search_fts (
                    record_type, record_id, profile_id, source, timestamp, title_or_sheet, body, sender
                )
                VALUES ('excel_record', ?, ?, 'excel', ?, ?, ?, '')
                """,
                (rec_id, profile_id, timestamp, sheet_name, searchable_text),
            )
            return rec_id

    def search_fts(
        self,
        keyword_query: str,
        profile_id: str = "default",
        source: str | None = None,
        sender: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Search indexed records using FTS5 keyword matching and parameterized SQL filters."""
        fts_expr = build_fts_query(keyword_query)
        clauses = ["profile_id = ?"]
        params: list[Any] = [profile_id]

        if fts_expr:
            clauses.append("search_fts MATCH ?")
            params.append(fts_expr)
        if source:
            clauses.append("source = ?")
            params.append(source)
        if sender:
            clauses.append("LOWER(sender) LIKE ?")
            params.append(f"%{sender.strip().lower()}%")
        if date_from:
            clauses.append("timestamp >= ?")
            params.append(date_from)
        if date_to:
            bound = f"{date_to}T23:59:59" if len(date_to) == 10 else date_to
            clauses.append("timestamp <= ?")
            params.append(bound)

        where_sql = " AND ".join(clauses)
        order_sql = "bm25(search_fts)" if fts_expr else "timestamp DESC"
        sql = f"""
            SELECT record_type, record_id, profile_id, source, timestamp, title_or_sheet, body, sender
            FROM search_fts
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ?
        """
        params.append(limit)

        with self.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
            if not rows and fts_expr and " AND " in fts_expr:
                or_expr = build_fts_query(keyword_query, operator="OR")
                or_params = [or_expr if p == fts_expr else p for p in params]
                rows = conn.execute(sql, or_params).fetchall()
            results = [dict(r) for r in rows]
            item_ids = [int(r["record_id"]) for r in results if r.get("record_type") == "source_item"]
            if item_ids:
                placeholders = ",".join("?" for _ in item_ids)
                url_rows = conn.execute(
                    f"SELECT id, source_url_or_path FROM source_items WHERE id IN ({placeholders})",
                    item_ids,
                ).fetchall()
                url_by_id = {int(u["id"]): str(u["source_url_or_path"] or "") for u in url_rows}
                for r in results:
                    if r.get("record_type") == "source_item":
                        r["source_url_or_path"] = url_by_id.get(int(r["record_id"]), "")
            return results

    def record_search_history(self, query: str, result_summary: str = "", profile_id: str = "default") -> None:
        """Store search query in local history."""
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO search_history (profile_id, query, result_summary) VALUES (?, ?, ?)",
                (profile_id, query, result_summary),
            )
