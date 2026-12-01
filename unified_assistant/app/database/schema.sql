-- Initial SQLite + FTS5 schema for Unified Information Retrieval Assistant
-- Keyword & structured search only (no vector database or embeddings).

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL DEFAULT 'default',
    provider TEXT NOT NULL,
    account_identifier TEXT NOT NULL,
    status TEXT NOT NULL,
    token_reference TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(profile_id, provider, account_identifier)
);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL DEFAULT 'default',
    display_name TEXT NOT NULL,
    primary_email TEXT DEFAULT '',
    phone_number TEXT DEFAULT '',
    aliases TEXT NOT NULL DEFAULT '[]',
    verified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_people_profile_email ON people(profile_id, primary_email);
CREATE INDEX IF NOT EXISTS idx_people_profile_phone ON people(profile_id, phone_number);

CREATE TABLE IF NOT EXISTS source_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL DEFAULT 'default',
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    person_id INTEGER REFERENCES people(id) ON DELETE SET NULL,
    sender TEXT NOT NULL DEFAULT '',
    recipient TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    body_text TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL DEFAULT '',
    source_url_or_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(profile_id, source, external_id)
);

CREATE INDEX IF NOT EXISTS idx_source_items_profile_source ON source_items(profile_id, source);
CREATE INDEX IF NOT EXISTS idx_source_items_timestamp ON source_items(timestamp);
CREATE INDEX IF NOT EXISTS idx_source_items_person ON source_items(person_id);

CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_item_id INTEGER NOT NULL REFERENCES source_items(id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    mime_type TEXT NOT NULL DEFAULT '',
    extracted_text TEXT NOT NULL DEFAULT '',
    extracted_text_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS excel_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL DEFAULT 'default',
    file_path TEXT NOT NULL,
    file_hash TEXT NOT NULL DEFAULT '',
    modified_at TEXT NOT NULL DEFAULT '',
    scan_status TEXT NOT NULL DEFAULT 'pending',
    error_message TEXT NOT NULL DEFAULT '',
    last_scanned_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(profile_id, file_path)
);

CREATE TABLE IF NOT EXISTS excel_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL DEFAULT 'default',
    excel_file_id INTEGER NOT NULL REFERENCES excel_files(id) ON DELETE CASCADE,
    sheet_name TEXT NOT NULL,
    row_number INTEGER NOT NULL,
    searchable_text TEXT NOT NULL,
    structured_values TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_excel_records_file ON excel_records(excel_file_id);

CREATE TABLE IF NOT EXISTS search_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL DEFAULT 'default',
    query TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    result_summary TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL DEFAULT 'default',
    identifier TEXT NOT NULL,
    cursor_or_hash TEXT NOT NULL DEFAULT '',
    last_checked_at TEXT NOT NULL DEFAULT (datetime('now')),
    status TEXT NOT NULL DEFAULT 'idle',
    UNIQUE(profile_id, identifier)
);

-- FTS5 full-text keyword index over source_items and excel_records
CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
    record_type UNINDEXED,
    record_id UNINDEXED,
    profile_id UNINDEXED,
    source UNINDEXED,
    timestamp UNINDEXED,
    title_or_sheet,
    body,
    sender
);
