"""Read-only local Excel/CSV connector with structured indexing and Watchdog monitoring."""

from __future__ import annotations

import csv
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.database.db import DatabaseManager
from app.services.file_discovery import (
    compute_file_hash,
    discover_excel_files,
    is_protected_or_root_path,
    is_supported_excel_file,
)

logger = logging.getLogger("unified_assistant.excel")


@dataclass
class ExtractedRow:
    """Structured row extracted from a spreadsheet."""

    sheet_name: str
    row_number: int
    structured_values: dict[str, Any]
    searchable_text: str


@dataclass
class ScanSummary:
    """Summary of an approved-folder Excel scan."""

    scanned_files: int = 0
    skipped_unchanged: int = 0
    indexed_rows: int = 0
    errors: list[dict[str, str]] | None = None

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []


def _normalize_headers(raw_headers: list[Any]) -> list[str]:
    headers: list[str] = []
    seen: dict[str, int] = {}
    for idx, val in enumerate(raw_headers, start=1):
        base = str(val).strip() if val is not None and str(val).strip() else f"Column_{idx}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        headers.append(base if count == 1 else f"{base}_{count}")
    return headers


def _row_to_extracted(sheet_name: str, row_number: int, headers: list[str], values: list[Any]) -> ExtractedRow | None:
    structured: dict[str, Any] = {}
    parts: list[str] = []
    for col_idx, raw_val in enumerate(values):
        col_name = headers[col_idx] if col_idx < len(headers) else f"Column_{col_idx + 1}"
        if raw_val is None:
            continue
        text_val = str(raw_val).strip()
        if not text_val:
            continue
        structured[col_name] = text_val
        parts.append(f"{col_name}: {text_val}")

    if not structured:
        return None

    searchable = " | ".join(parts)
    return ExtractedRow(
        sheet_name=sheet_name,
        row_number=row_number,
        structured_values=structured,
        searchable_text=searchable,
    )


def extract_rows_from_file(path: Path) -> list[ExtractedRow]:
    """Read a spreadsheet in read-only mode and return structured row records."""
    suffix = path.suffix.lower()
    rows: list[ExtractedRow] = []

    if suffix in {".xlsx", ".xlsm"}:
        wb = openpyxl.load_workbook(filename=path, read_only=True, data_only=True)
        try:
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                headers: list[str] | None = None
                for row_idx, raw_row in enumerate(ws.iter_rows(values_only=True), start=1):
                    values = list(raw_row)
                    if not any(v is not None and str(v).strip() for v in values):
                        continue
                    if headers is None:
                        headers = _normalize_headers(values)
                        continue
                    extracted = _row_to_extracted(sheet_name, row_idx, headers, values)
                    if extracted:
                        rows.append(extracted)
        finally:
            wb.close()
        return rows

    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            headers = None
            for row_idx, values in enumerate(reader, start=1):
                if not any(str(v).strip() for v in values):
                    continue
                if headers is None:
                    headers = _normalize_headers(values)
                    continue
                extracted = _row_to_extracted("CSV", row_idx, headers, values)
                if extracted:
                    rows.append(extracted)
        return rows

    if suffix == ".xls":
        excel_book = pd.read_excel(path, sheet_name=None, engine="xlrd")
        for sheet_name, df in excel_book.items():
            headers = _normalize_headers(list(df.columns))
            for idx, series in enumerate(df.itertuples(index=False, name=None), start=2):
                values = [None if pd.isna(v) else v for v in series]
                extracted = _row_to_extracted(str(sheet_name), idx, headers, values)
                if extracted:
                    rows.append(extracted)
        return rows

    raise ValueError(f"Unsupported Excel extension: {suffix}")


class ExcelConnector:
    """Coordinates approved-folder scanning, incremental SQLite/FTS5 indexing, and Watchdog."""

    def __init__(self, db: DatabaseManager, profile_id: str = "default") -> None:
        self.db = db
        self.profile_id = profile_id
        self._observer: Observer | None = None

    def index_file(self, path: Path, file_hash: str | None = None, modified_at: str = "") -> tuple[str, int]:
        """Index a single Excel/CSV file if new or changed. Returns (status, row_count)."""
        resolved = path.resolve()
        current_hash = file_hash or compute_file_hash(resolved)

        with self.db.connection() as conn:
            existing = conn.execute(
                "SELECT id, file_hash, scan_status FROM excel_files WHERE profile_id = ? AND file_path = ?",
                (self.profile_id, str(resolved)),
            ).fetchone()
            if existing and existing["file_hash"] == current_hash and existing["scan_status"] == "indexed":
                return ("unchanged", 0)

        try:
            extracted_rows = extract_rows_from_file(resolved)
        except Exception as exc:
            error_msg = f"{type(exc).__name__}: {exc}"
            logger.warning("Failed to read Excel file %s: %s", resolved, error_msg)
            self._upsert_excel_file(
                file_path=str(resolved),
                file_hash=current_hash,
                modified_at=modified_at,
                scan_status="error",
                error_message=error_msg,
            )
            return ("error", 0)

        excel_file_id = self._upsert_excel_file(
            file_path=str(resolved),
            file_hash=current_hash,
            modified_at=modified_at,
            scan_status="indexed",
            error_message="",
        )

        # Clear old records and FTS entries for this workbook before inserting fresh rows
        with self.db.connection() as conn:
            old_ids = conn.execute(
                "SELECT id FROM excel_records WHERE excel_file_id = ?",
                (excel_file_id,),
            ).fetchall()
            for old_row in old_ids:
                conn.execute(
                    "DELETE FROM search_fts WHERE record_type = 'excel_record' AND record_id = ?",
                    (int(old_row["id"]),),
                )
            conn.execute("DELETE FROM excel_records WHERE excel_file_id = ?", (excel_file_id,))

        for row in extracted_rows:
            self.db.insert_excel_record(
                excel_file_id=excel_file_id,
                sheet_name=row.sheet_name,
                row_number=row.row_number,
                searchable_text=row.searchable_text,
                structured_values=row.structured_values,
                timestamp=modified_at,
                profile_id=self.profile_id,
            )

        return ("indexed", len(extracted_rows))

    def _upsert_excel_file(
        self,
        file_path: str,
        file_hash: str,
        modified_at: str,
        scan_status: str,
        error_message: str,
    ) -> int:
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO excel_files (
                    profile_id, file_path, file_hash, modified_at, scan_status, error_message, last_scanned_at
                )
                VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(profile_id, file_path) DO UPDATE SET
                    file_hash = excluded.file_hash,
                    modified_at = excluded.modified_at,
                    scan_status = excluded.scan_status,
                    error_message = excluded.error_message,
                    last_scanned_at = datetime('now')
                """,
                (self.profile_id, file_path, file_hash, modified_at, scan_status, error_message),
            )
            row = conn.execute(
                "SELECT id FROM excel_files WHERE profile_id = ? AND file_path = ?",
                (self.profile_id, file_path),
            ).fetchone()
            return int(row["id"])

    def scan_folders(self, approved_folders: list[Path]) -> ScanSummary:
        """Discover and incrementally index spreadsheets in approved folders."""
        summary = ScanSummary()
        files = discover_excel_files(approved_folders)
        for item in files:
            status, count = self.index_file(
                item.path, file_hash=item.file_hash, modified_at=item.modified_at
            )
            if status == "unchanged":
                summary.skipped_unchanged += 1
            elif status == "indexed":
                summary.scanned_files += 1
                summary.indexed_rows += count
            elif status == "error":
                summary.errors.append({"file": str(item.path), "status": "error"})
        return summary

    def list_indexed_files(self) -> list[dict[str, Any]]:
        """Return all discovered/indexed Excel files and their scan statuses."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, file_path, file_hash, modified_at, scan_status, error_message, last_scanned_at
                FROM excel_files
                WHERE profile_id = ?
                ORDER BY file_path
                """,
                (self.profile_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def search_rows(self, keyword_query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search indexed Excel rows via FTS5 and attach workbook, sheet, and row references."""
        hits = self.db.search_fts(
            keyword_query=keyword_query,
            profile_id=self.profile_id,
            source="excel",
            limit=limit,
        )
        if not hits:
            return []

        record_ids = [int(h["record_id"]) for h in hits]
        placeholders = ",".join("?" for _ in record_ids)
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT er.id AS record_id, ef.file_path, er.sheet_name, er.row_number,
                       er.searchable_text, er.structured_values, ef.modified_at
                FROM excel_records er
                JOIN excel_files ef ON ef.id = er.excel_file_id
                WHERE er.id IN ({placeholders})
                """,
                record_ids,
            ).fetchall()
            by_id = {int(r["record_id"]): dict(r) for r in rows}

        results: list[dict[str, Any]] = []
        for hit in hits:
            detail = by_id.get(int(hit["record_id"]))
            if not detail:
                continue
            detail["structured_values"] = json.loads(detail["structured_values"])
            detail["file_name"] = Path(detail["file_path"]).name
            results.append(detail)
        return results

    def start_watching(self, approved_folders: list[Path]) -> None:
        """Start Watchdog observer for approved folders."""
        self.stop_watching()
        handler = _ExcelChangeHandler(self)
        observer = Observer()
        scheduled_any = False
        for folder in approved_folders:
            if folder.exists() and folder.is_dir() and not is_protected_or_root_path(folder):
                observer.schedule(handler, str(folder), recursive=True)
                scheduled_any = True
        if scheduled_any:
            observer.start()
            self._observer = observer

    def stop_watching(self) -> None:
        """Stop active Watchdog observer if running."""
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=2.0)
            self._observer = None


class _ExcelChangeHandler(FileSystemEventHandler):
    """Re-indexes modified or created spreadsheets detected by Watchdog."""

    def __init__(self, connector: ExcelConnector) -> None:
        super().__init__()
        self._connector = connector

    def on_created(self, event: FileSystemEvent) -> None:
        self._handle(event)

    def on_modified(self, event: FileSystemEvent) -> None:
        self._handle(event)

    def _handle(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        path = Path(str(event.src_path))
        if is_supported_excel_file(path):
            self._connector.index_file(path)
