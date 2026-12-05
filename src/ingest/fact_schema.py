"""Generation fact-table schema ported from feat/core-pipeline at 66363dc."""

FACT_SCHEMA = """
CREATE TABLE IF NOT EXISTS product_range (
    id INTEGER PRIMARY KEY,
    family_code TEXT NOT NULL,
    family_key TEXT NOT NULL,
    product_code TEXT NOT NULL,
    code_key TEXT NOT NULL,
    length_mm REAL, tl_mm REAL, d_mm REAL, pu INTEGER, material_no TEXT,
    extra TEXT,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER, page_pdf INTEGER,
    valid INTEGER DEFAULT 1, issues TEXT
);

CREATE TABLE IF NOT EXISTS product_application (
    id INTEGER PRIMARY KEY, family_code TEXT, family_key TEXT, substrate TEXT, quality TEXT,
    thickness TEXT, setting_depth TEXT, extra TEXT,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS combine_with (
    id INTEGER PRIMARY KEY, family_code TEXT, family_key TEXT, partner_code TEXT, partner_key TEXT,
    partner_type TEXT, description TEXT,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS system_matrix (
    id INTEGER PRIMARY KEY, substrate TEXT, fastener_material TEXT, fastener_code TEXT, fastener_key TEXT,
    system TEXT, kind TEXT, component_code TEXT, component_key TEXT, footnote TEXT, recommended INTEGER,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS cat_article (
    id INTEGER PRIMARY KEY, catalogue TEXT, product_code TEXT, code_key TEXT, family_key TEXT,
    length_mm REAL, pu INTEGER, art_no TEXT, description TEXT,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS cat_selection (
    id INTEGER PRIMARY KEY, catalogue TEXT, substrate TEXT, system_header TEXT, fastener_family TEXT,
    stress_plate TEXT, sleeve_family TEXT, variant TEXT, cl_max_mm INTEGER,
    sleeve_code TEXT, sleeve_pu INTEGER, sleeve_art TEXT,
    fastener_code TEXT, fastener_pu INTEGER, fastener_art TEXT,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS hardboard_predrill (
    id INTEGER PRIMARY KEY, board TEXT, cover_mm TEXT, roof_mm TEXT, system TEXT, membrane TEXT,
    material TEXT, value TEXT, footnote TEXT,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER, page_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS isoweld_pullthrough (
    id INTEGER PRIMARY KEY, type TEXT, name TEXT, oem TEXT, thickness_mm REAL, thickness_raw TEXT,
    design_n REAL, limited_n REAL, comment TEXT, extra TEXT,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), row_no INTEGER, page INTEGER
);

CREATE TABLE IF NOT EXISTS supersession (
    id INTEGER PRIMARY KEY, memo_id TEXT, effective_date TEXT, change_type TEXT,
    old_code TEXT, old_key TEXT, new_code TEXT, new_key TEXT, old_sap TEXT, new_sap TEXT,
    attribute TEXT, old_value TEXT, new_value TEXT, scope_note TEXT,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER, quote TEXT
);

CREATE TABLE IF NOT EXISTS aliases (
    term TEXT, lang TEXT, canon TEXT, doc_id TEXT NOT NULL REFERENCES documents(doc_id), page INTEGER,
    PRIMARY KEY(term, lang)
);

CREATE INDEX IF NOT EXISTS pr_key ON product_range(code_key);

CREATE INDEX IF NOT EXISTS pr_fam ON product_range(family_key);

CREATE INDEX IF NOT EXISTS pr_mat ON product_range(material_no);

CREATE INDEX IF NOT EXISTS ca_art ON cat_article(art_no);

CREATE INDEX IF NOT EXISTS ca_key ON cat_article(code_key);
"""
