"""SQLite schema for the derived store (SFS_DERIVED_DIR/sfs.db). Contract shared by ingest, retrieval and gates.

Every fact row carries provenance: doc_id + page (printed) + page_pdf so answers can cite document and page.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = r"""
PRAGMA journal_mode=WAL;

-- one row per source file
CREATE TABLE IF NOT EXISTS docs (
    doc_id TEXT PRIMARY KEY,          -- stable short id, e.g. 'ps_bs-6.1' / 'cat_de_2025' / 'fri_2022_003_main'
    path TEXT NOT NULL,               -- relative to SFS_DATA_DIR
    family TEXT NOT NULL,             -- product_sheet | catalogue | hardboard | isoweld_xlsx | fr_info | dop | warranty |
                                      -- eta | fm_coc | epd | manual | ym | roof_calc | contact | image | other
    role TEXT NOT NULL,               -- core | memo | attachment | cert | warranty | manual | low | excluded
    title TEXT NOT NULL,              -- human citation title, e.g. 'Product Sheet BS-6,1' / 'Flachdach-Katalog 2025'
    lang TEXT,                        -- de | en | fr | it | multi
    version TEXT,                     -- e.g. 'V3.01'
    doc_date TEXT,                    -- ISO date of the document itself
    effective_date TEXT,              -- ISO date used for newest-wins (memo date for attachments)
    superseded_by TEXT,               -- doc_id or free text note
    exclude_reason TEXT,              -- why role='excluded'
    n_pages INTEGER,
    page_offset INTEGER DEFAULT 0     -- printed = pdf_page - page_offset (when uniform)
);

-- one row per (doc, pdf page) with text; header = contextual header prepended for retrieval
CREATE TABLE IF NOT EXISTS pages (
    page_uid INTEGER PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES docs(doc_id),
    page_pdf INTEGER NOT NULL,        -- 1-based
    page_printed INTEGER,             -- number used in citations
    section TEXT,                     -- e.g. 'Product Range', 'Products to combine with', language code for DoPs
    lang TEXT,
    header TEXT NOT NULL,             -- e.g. 'Product Sheet BS-6,1 | V3.01 | p. 2 | Product Range'
    text TEXT NOT NULL,
    codes TEXT,                       -- space-separated canonical code keys found on the page
    n_chars INTEGER
);
CREATE INDEX IF NOT EXISTS pages_doc ON pages(doc_id, page_pdf);

CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(
    header, text, codes, content='pages', content_rowid='page_uid', tokenize='unicode61 remove_diacritics 2'
);

-- ---------- fact tables ----------
CREATE TABLE IF NOT EXISTS product_range (
    id INTEGER PRIMARY KEY,
    family_code TEXT NOT NULL,        -- display, e.g. 'BS-6,1'
    family_key TEXT NOT NULL,         -- codes.key(family) e.g. 'BS6,1'
    product_code TEXT NOT NULL,       -- display, e.g. 'BS-6,1×300'
    code_key TEXT NOT NULL,           -- codes.key(product_code)
    length_mm REAL, tl_mm REAL, d_mm REAL, pu INTEGER, material_no TEXT,
    extra TEXT,                       -- JSON of other columns
    doc_id TEXT NOT NULL, page INTEGER, page_pdf INTEGER, valid INTEGER DEFAULT 1, issues TEXT
);
CREATE INDEX IF NOT EXISTS pr_key ON product_range(code_key);
CREATE INDEX IF NOT EXISTS pr_fam ON product_range(family_key);
CREATE INDEX IF NOT EXISTS pr_mat ON product_range(material_no);

CREATE TABLE IF NOT EXISTS product_application (   -- substrate suitability from product sheet p.1 Application table
    id INTEGER PRIMARY KEY, family_code TEXT, family_key TEXT, substrate TEXT, quality TEXT,
    thickness TEXT, setting_depth TEXT, extra TEXT, doc_id TEXT, page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS combine_with (          -- 'Products to combine with'
    id INTEGER PRIMARY KEY, family_code TEXT, family_key TEXT, partner_code TEXT, partner_key TEXT,
    partner_type TEXT, description TEXT, doc_id TEXT, page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS system_matrix (         -- System & Product Overview compatibility matrix
    id INTEGER PRIMARY KEY, substrate TEXT, fastener_material TEXT, fastener_code TEXT, fastener_key TEXT,
    system TEXT, kind TEXT, component_code TEXT, component_key TEXT, footnote TEXT, recommended INTEGER,
    doc_id TEXT, page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS cat_article (           -- catalogue article tables (code, length, PU, article no.)
    id INTEGER PRIMARY KEY, catalogue TEXT, product_code TEXT, code_key TEXT, family_key TEXT,
    length_mm REAL, pu INTEGER, art_no TEXT, description TEXT, doc_id TEXT, page INTEGER, page_pdf INTEGER
);
CREATE INDEX IF NOT EXISTS ca_art ON cat_article(art_no);
CREATE INDEX IF NOT EXISTS ca_key ON cat_article(code_key);

CREATE TABLE IF NOT EXISTS cat_selection (         -- catalogue CL selection tables
    id INTEGER PRIMARY KEY, catalogue TEXT, substrate TEXT, system_header TEXT, fastener_family TEXT,
    stress_plate TEXT, sleeve_family TEXT, variant TEXT, cl_max_mm INTEGER,
    sleeve_code TEXT, sleeve_pu INTEGER, sleeve_art TEXT,
    fastener_code TEXT, fastener_pu INTEGER, fastener_art TEXT,
    doc_id TEXT, page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS hardboard_predrill (
    id INTEGER PRIMARY KEY, board TEXT, cover_mm TEXT, roof_mm TEXT, system TEXT, membrane TEXT,
    material TEXT, value TEXT, footnote TEXT, doc_id TEXT, page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS isoweld_pullthrough (
    id INTEGER PRIMARY KEY, type TEXT, name TEXT, oem TEXT, thickness_mm REAL, thickness_raw TEXT,
    design_n REAL, limited_n REAL, comment TEXT, extra TEXT, doc_id TEXT, row_no INTEGER
);

CREATE TABLE IF NOT EXISTS supersession (
    id INTEGER PRIMARY KEY, memo_id TEXT, effective_date TEXT, change_type TEXT,
    old_code TEXT, old_key TEXT, new_code TEXT, new_key TEXT, old_sap TEXT, new_sap TEXT,
    attribute TEXT, old_value TEXT, new_value TEXT, scope_note TEXT, doc_id TEXT, page INTEGER, quote TEXT
);

CREATE TABLE IF NOT EXISTS dop (
    id INTEGER PRIMARY KEY, product_code TEXT, code_key TEXT, category TEXT, issue_date TEXT, eta_ref TEXT,
    languages TEXT, fields TEXT, doc_id TEXT, page INTEGER
);

CREATE TABLE IF NOT EXISTS warranty (
    id INTEGER PRIMARY KEY, product_code TEXT, code_key TEXT, years INTEGER, version_date TEXT,
    template_id TEXT, category TEXT, doc_id TEXT
);

CREATE TABLE IF NOT EXISTS aliases (term TEXT, lang TEXT, canon TEXT, PRIMARY KEY(term, lang));

-- validation log: every rejected/flagged row with reason (rows are excluded, never silently kept)
CREATE TABLE IF NOT EXISTS validation_log (
    id INTEGER PRIMARY KEY, tbl TEXT, doc_id TEXT, page INTEGER, severity TEXT, message TEXT, payload TEXT
);
"""


def connect(db_path: Path, *, create: bool = False) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    if create:
        con.executescript(SCHEMA)
    return con
