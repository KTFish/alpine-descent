"""SQLite schema shared by ingest and retrieval."""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY NOT NULL,
    file_paths TEXT NOT NULL,
    sha256 TEXT UNIQUE NOT NULL,
    doc_type TEXT NOT NULL,
    title TEXT NOT NULL,
    language TEXT,
    doc_date TEXT,
    date_source TEXT NOT NULL DEFAULT 'none',
    version TEXT,
    page_count INTEGER,
    is_latest INTEGER NOT NULL DEFAULT 1,
    superseded_by TEXT REFERENCES documents(doc_id),
    status TEXT NOT NULL CHECK (status IN ('read', 'skipped')),
    note TEXT NOT NULL,
    product_codes TEXT NOT NULL DEFAULT '[]',
    metadata_notes TEXT NOT NULL DEFAULT '{}',
    path_decisions TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS pages (
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    page INTEGER NOT NULL CHECK (page >= 1),
    decision TEXT NOT NULL CHECK (decision IN ('read', 'skipped')),
    reason TEXT NOT NULL,
    same_as_doc_id TEXT,
    same_as_page INTEGER,
    language TEXT,
    language_confidence REAL,
    char_count INTEGER,
    text_sha256 TEXT,
    PRIMARY KEY (doc_id, page),
    FOREIGN KEY (same_as_doc_id, same_as_page) REFERENCES pages(doc_id, page)
        ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE IF NOT EXISTS repeated_lines (
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    line_sha256 TEXT NOT NULL,
    first_page INTEGER NOT NULL,
    page_count INTEGER NOT NULL,
    PRIMARY KEY (doc_id, line_sha256)
);

CREATE TABLE IF NOT EXISTS text_pieces (
    piece_id TEXT PRIMARY KEY NOT NULL,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    page INTEGER,
    location TEXT,
    bbox TEXT,
    order_no INTEGER NOT NULL,
    kind TEXT NOT NULL,
    heading TEXT,
    text TEXT NOT NULL,
    language TEXT,
    product_codes TEXT NOT NULL DEFAULT '[]',
    read_by TEXT NOT NULL,
    CHECK (page IS NOT NULL OR location IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS products (
    product_code TEXT PRIMARY KEY NOT NULL,
    category TEXT NOT NULL,
    has_product_sheet INTEGER NOT NULL,
    source_doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS product_aliases (
    alias TEXT NOT NULL,
    product_code TEXT NOT NULL REFERENCES products(product_code) ON DELETE CASCADE,
    source_doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    PRIMARY KEY (alias, product_code, source_doc_id)
);

CREATE TABLE IF NOT EXISTS product_changes (
    product_code TEXT NOT NULL,
    change TEXT NOT NULL,
    detail TEXT,
    change_date TEXT,
    source_doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    checked_by_hand INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (product_code, change, source_doc_id)
);

CREATE TABLE IF NOT EXISTS warranty_templates (
    template_id TEXT PRIMARY KEY NOT NULL,
    years INTEGER NOT NULL,
    edition_date TEXT NOT NULL,
    scope TEXT NOT NULL,
    example_doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS warranties (
    doc_id TEXT PRIMARY KEY NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    product_code TEXT,
    family TEXT NOT NULL,
    years INTEGER NOT NULL,
    edition_date TEXT NOT NULL,
    template_id TEXT REFERENCES warranty_templates(template_id) ON DELETE SET NULL,
    is_latest INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS text_pieces_document ON text_pieces(doc_id, page, order_no);
"""


def open_index(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(SCHEMA)
    return connection
