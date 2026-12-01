"""Attachment text extraction for PDF, DOCX, XLSX, CSV, and TXT files."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import docx
import fitz  # PyMuPDF
import openpyxl

SUPPORTED_ATTACHMENT_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".xlsm", ".csv", ".txt"}


@dataclass(frozen=True)
class AttachmentResult:
    """Result of extracting text from an email attachment."""

    file_name: str
    status: str  # extracted | unsupported | empty_or_scanned | error
    extracted_text: str
    message: str = ""


def extract_attachment_text(file_path: Path) -> AttachmentResult:
    """Extract readable text from supported attachments or report unsupported/error status."""
    ext = file_path.suffix.lower()
    if ext not in SUPPORTED_ATTACHMENT_EXTENSIONS:
        return AttachmentResult(
            file_name=file_path.name,
            status="unsupported",
            extracted_text="",
            message=f"Unsupported attachment format: {ext or 'unknown'}",
        )

    try:
        if ext == ".pdf":
            return _extract_pdf(file_path)
        if ext == ".docx":
            return _extract_docx(file_path)
        if ext in {".xlsx", ".xlsm"}:
            return _extract_xlsx(file_path)
        if ext == ".csv":
            return _extract_csv(file_path)
        return _extract_txt(file_path)
    except Exception as exc:
        return AttachmentResult(
            file_name=file_path.name,
            status="error",
            extracted_text="",
            message=f"{type(exc).__name__}: {exc}",
        )


def _extract_pdf(file_path: Path) -> AttachmentResult:
    doc = fitz.open(file_path)
    try:
        pages = [page.get_text("text").strip() for page in doc]
    finally:
        doc.close()
    text = "\n".join(p for p in pages if p).strip()
    if not text:
        return AttachmentResult(
            file_name=file_path.name,
            status="empty_or_scanned",
            extracted_text="",
            message="PDF contains no selectable text (may be scanned; OCR not enabled in MVP).",
        )
    return AttachmentResult(file_name=file_path.name, status="extracted", extracted_text=text)


def _extract_docx(file_path: Path) -> AttachmentResult:
    document = docx.Document(str(file_path))
    parts = [p.text.strip() for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if row_text:
                parts.append(row_text)
    text = "\n".join(parts).strip()
    return AttachmentResult(file_name=file_path.name, status="extracted", extracted_text=text)


def _extract_xlsx(file_path: Path) -> AttachmentResult:
    wb = openpyxl.load_workbook(filename=file_path, read_only=True, data_only=True)
    lines: list[str] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                if cells:
                    lines.append(f"[{sheet_name} row {row_idx}] " + " | ".join(cells))
    finally:
        wb.close()
    return AttachmentResult(file_name=file_path.name, status="extracted", extracted_text="\n".join(lines))


def _extract_csv(file_path: Path) -> AttachmentResult:
    lines: list[str] = []
    with file_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        for row_idx, row in enumerate(csv.reader(handle), start=1):
            cells = [c.strip() for c in row if c.strip()]
            if cells:
                lines.append(f"[row {row_idx}] " + " | ".join(cells))
    return AttachmentResult(file_name=file_path.name, status="extracted", extracted_text="\n".join(lines))


def _extract_txt(file_path: Path) -> AttachmentResult:
    text = file_path.read_text(encoding="utf-8-sig", errors="replace").strip()
    return AttachmentResult(file_name=file_path.name, status="extracted", extracted_text=text)
