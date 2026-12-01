"""Phase 4 tests: Excel/CSV discovery, structured extraction, incremental hashing, and Watchdog."""

import time
from pathlib import Path

import openpyxl

from app.connectors.excel_connector import ExcelConnector
from app.database.db import DatabaseManager
from app.services.file_discovery import discover_excel_files, is_protected_or_root_path


def _create_sample_workbook(path: Path, rows: list[list[object]]) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Milestones"
    for row in rows:
        ws.append(row)
    wb.save(path)
    wb.close()


def test_discovery_skips_lock_files_and_blocks_system_roots(tmp_path: Path) -> None:
    """Discovery skips ~$ temp files and rejects root/system folders."""
    _create_sample_workbook(tmp_path / "budget.xlsx", [["Owner", "Amount"], ["Rahul", 5000]])
    (tmp_path / "~$budget.xlsx").write_text("lock", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignore", encoding="utf-8")

    found = discover_excel_files([tmp_path])
    assert len(found) == 1
    assert found[0].path.name == "budget.xlsx"
    assert is_protected_or_root_path(Path("C:\\")) is True


def test_excel_and_csv_indexing_preserves_sheet_and_row_references(tmp_path: Path) -> None:
    """Rows are indexed into SQLite + FTS5 with exact file, sheet, and row references."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    connector = ExcelConnector(db)

    xlsx_path = tmp_path / "project_tracker.xlsx"
    _create_sample_workbook(
        xlsx_path,
        [
            ["Owner", "Project", "Status"],
            ["Rahul", "Tracker", "On Track"],
            ["Anita", "Payroll", "Completed"],
        ],
    )
    csv_path = tmp_path / "vendors.csv"
    csv_path.write_text("Vendor,Category\nAcme Corp,Cloud\n", encoding="utf-8")

    summary = connector.scan_folders([tmp_path])
    assert summary.scanned_files == 2
    assert summary.indexed_rows == 3

    # Second scan without edits skips unchanged files
    second = connector.scan_folders([tmp_path])
    assert second.skipped_unchanged == 2
    assert second.scanned_files == 0

    hits = connector.search_rows("Tracker")
    assert len(hits) == 1
    assert hits[0]["file_name"] == "project_tracker.xlsx"
    assert hits[0]["sheet_name"] == "Milestones"
    assert hits[0]["row_number"] == 2
    assert hits[0]["structured_values"]["Owner"] == "Rahul"

    # Modifying workbook re-indexes cleanly without duplicates
    _create_sample_workbook(
        xlsx_path,
        [
            ["Owner", "Project", "Status"],
            ["Rahul", "Tracker", "Delayed"],
        ],
    )
    third = connector.scan_folders([tmp_path])
    assert third.scanned_files == 1
    updated_hits = connector.search_rows("Tracker")
    assert len(updated_hits) == 1
    assert updated_hits[0]["structured_values"]["Status"] == "Delayed"


def test_corrupt_workbook_records_error_without_crashing(tmp_path: Path) -> None:
    """Corrupt or unreadable files record scan_status='error' cleanly."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    connector = ExcelConnector(db)

    bad_file = tmp_path / "corrupt.xlsx"
    bad_file.write_bytes(b"not-a-valid-xlsx-zip")

    summary = connector.scan_folders([tmp_path])
    assert len(summary.errors) == 1
    files = connector.list_indexed_files()
    assert files[0]["scan_status"] == "error"
    assert files[0]["error_message"]


def test_watchdog_detects_new_workbook(tmp_path: Path) -> None:
    """Watchdog observer indexes newly created Excel files automatically."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    connector = ExcelConnector(db)

    connector.start_watching([tmp_path])
    try:
        new_book = tmp_path / "live_watch.xlsx"
        _create_sample_workbook(new_book, [["Owner", "Topic"], ["Rahul", "Budget"]])

        deadline = time.monotonic() + 4.0
        hits = []
        while time.monotonic() < deadline:
            hits = connector.search_rows("Budget")
            if hits:
                break
            time.sleep(0.15)
        assert len(hits) == 1
        assert hits[0]["file_name"] == "live_watch.xlsx"
    finally:
        connector.stop_watching()
