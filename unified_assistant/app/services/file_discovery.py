"""Approved-folder discovery for local Excel and CSV files."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SUPPORTED_EXCEL_EXTENSIONS = {".xlsx", ".xlsm", ".xls", ".csv"}

_PROTECTED_DIR_NAMES = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "$recycle.bin",
    "system volume information",
}


@dataclass(frozen=True)
class DiscoveredFile:
    """Metadata for a discovered spreadsheet file."""

    path: Path
    file_hash: str
    modified_at: str


def is_protected_or_root_path(folder: Path) -> bool:
    """Return True if folder is a drive root or a protected Windows system directory."""
    resolved = folder.resolve()
    if resolved == resolved.parent:
        return True
    lowered_parts = {part.lower() for part in resolved.parts}
    return bool(lowered_parts & _PROTECTED_DIR_NAMES)


def is_supported_excel_file(path: Path) -> bool:
    """Check extension and skip temporary Excel lock files (~$)."""
    if not path.is_file():
        return False
    if path.name.startswith("~$"):
        return False
    return path.suffix.lower() in SUPPORTED_EXCEL_EXTENSIONS


def compute_file_hash(path: Path, chunk_size: int = 65536) -> str:
    """Compute SHA-256 hash of a file without modifying it."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def discover_excel_files(approved_folders: list[Path]) -> list[DiscoveredFile]:
    """Recursively discover supported spreadsheet files inside approved folders only."""
    discovered: list[DiscoveredFile] = []
    seen: set[Path] = set()

    for folder in approved_folders:
        if not folder.exists() or not folder.is_dir():
            continue
        if is_protected_or_root_path(folder):
            raise ValueError(f"Scanning root or protected system folder is not allowed: {folder}")

        for candidate in folder.rglob("*"):
            if not is_supported_excel_file(candidate):
                continue
            resolved = candidate.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)

            stat = resolved.stat()
            modified_iso = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
            file_hash = compute_file_hash(resolved)
            discovered.append(
                DiscoveredFile(path=resolved, file_hash=file_hash, modified_at=modified_iso)
            )

    return sorted(discovered, key=lambda item: str(item.path).lower())
