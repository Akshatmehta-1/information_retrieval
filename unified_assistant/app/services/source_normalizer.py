"""Normalize records from Gmail, Excel, and WhatsApp into a common evidence model."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class NormalizedEvidence(BaseModel):
    """Unified evidence item returned by keyword retrieval across all sources."""

    evidence_id: str
    source: Literal["gmail", "excel", "whatsapp"]
    title: str
    sender: str = ""
    timestamp: str = ""
    location: str
    snippet: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    score: float = 0.0


def normalize_source_item(row: dict[str, Any]) -> NormalizedEvidence:
    """Normalize a source_items / search_fts row for Gmail or WhatsApp."""
    source = str(row.get("source", "gmail"))
    norm_source: Literal["gmail", "excel", "whatsapp"] = (
        "whatsapp" if source == "whatsapp" else "gmail"
    )
    record_id = row.get("record_id") or row.get("id") or row.get("external_id", "")
    title = str(row.get("title_or_sheet") or row.get("subject") or "(No Subject)")
    sender = str(row.get("sender") or "")
    timestamp = str(row.get("timestamp") or "")
    body = str(row.get("body") or row.get("body_text") or "").strip()
    location = str(row.get("source_url_or_path") or f"{norm_source}://{record_id}")

    return NormalizedEvidence(
        evidence_id=f"{norm_source}:{record_id}",
        source=norm_source,
        title=title,
        sender=sender,
        timestamp=timestamp,
        location=location,
        snippet=body[:1200],
    )


def normalize_excel_hit(row: dict[str, Any]) -> NormalizedEvidence:
    """Normalize an Excel search hit with exact file, sheet, and row references."""
    file_path = str(row.get("file_path", ""))
    file_name = row.get("file_name") or (Path(file_path).name if file_path else "workbook.xlsx")
    sheet_name = str(row.get("sheet_name", "Sheet1"))
    row_number = int(row.get("row_number", 0))
    structured = row.get("structured_values") or {}
    searchable = str(row.get("searchable_text") or "")

    return NormalizedEvidence(
        evidence_id=f"excel:{row.get('record_id', '')}",
        source="excel",
        title=f"{file_name} ({sheet_name}, Row {row_number})",
        sender=str(structured.get("Owner") or structured.get("Sender") or ""),
        timestamp=str(row.get("modified_at") or ""),
        location=f"{file_name} | {sheet_name} | Row {row_number}",
        snippet=searchable[:1200],
        structured_data=structured if isinstance(structured, dict) else {},
    )
