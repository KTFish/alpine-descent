"""Phase 5 product vocabulary, evidenced aliases and change review candidates."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from src.common.codes import CodeMatcher, display_code, key, split
from src.ingest.catalogue_columns import is_link_section, row_codes, table_codes
from src.ingest.catalogue_evidence import CATALOGUE, recover_catalogue
from src.ingest.db import open_index
from src.ingest.manifest import _write, normalize_space
from src.ingest.metadata import PlanMismatch, warranty_metadata
from src.ingest.product_evidence import CHANGES, FR_ALIASES, REVIEWED_DATES, ChangeEvidence

_SHEET = re.compile(r"^(.+?)[_ ]+Product Sheet(?:[_ ]|$)", re.I)
_DOP = re.compile(r"^(.+?)[_ ]+Declaration of Performance(?:[_ ]|$)", re.I)
_ISSUE = re.compile(r"^(20\d{2})[_-](\d{3})")
_SKU = re.compile(r"[A-Z][A-Z0-9]*(?:[-/][A-Z0-9]+)*(?:[.,]\d+)?(?:[x×]\d+)?n?", re.I)
_BRANDED_PLATE = "Sarnafast IF-IG-C-82×40"
_PLATE = "IF-IG-C-82×40"
_CATALOGUE_COLUMNS = (
    "product code",
    "sleeve code",
    "fastener code",
    "bezeichnung",
    "produktcode",
    "code produit",
    "code de l’article",
    "désignation",
    "codice",
    "codice prodotto",
    "descrizione",
)
_CATEGORIES = {
    "02 Fasteners": "fastener",
    "03 Sleeves": "sleeve",
    "04 Stress Plates": "stress_plate",
    "Fasteners": "fastener",
    "Sleeves": "sleeve",
    "Stress Plates": "stress_plate",
}


@dataclass(frozen=True)
class Document:
    doc_id: str
    path: PurePosixPath
    kind: str
    date: str | None
    codes: tuple[str, ...]


@dataclass(frozen=True)
class Product:
    code: str
    category: str
    sheet: bool
    document: str


def _documents(db: sqlite3.Connection) -> list[Document]:
    return [
        Document(doc_id, PurePosixPath(json.loads(paths)[0]), kind, date, tuple(json.loads(codes)))
        for doc_id, paths, kind, date, codes in db.execute(
            "SELECT doc_id,file_paths,doc_type,doc_date,product_codes "
            "FROM documents WHERE status='read' ORDER BY file_paths"
        )
    ]


def _category(path: PurePosixPath) -> str:
    return next((_CATEGORIES[part] for part in path.parts if part in _CATEGORIES), "other")


def _asset_code(doc: Document) -> str | None:
    if doc.kind == "product_sheet":
        match = _SHEET.match(doc.path.stem)
    elif doc.kind == "dop":
        match = _DOP.match(doc.path.stem)
    else:
        return None
    return display_code(match[1]) if match else None


def _catalogue_codes(text: str) -> set[str]:
    codes = set()
    for field in text.split(" | "):
        label, _, raw = field.partition(": ")
        val = display_code(raw)
        if label.casefold() in _CATALOGUE_COLUMNS and _SKU.fullmatch(val) and re.search(r"\d", val):
            codes.add(val)
    return codes


def _canonical_plate(code: str) -> str:
    return _PLATE if key(code) == key(_BRANDED_PLATE) else code


def _fr_memos(documents: list[Document]) -> dict[str, Document]:
    memos = {}
    for doc in documents:
        if doc.kind == "fr_info" and doc.path.suffix.casefold() == ".pdf" and len(doc.path.parts) >= 4:
            match = _ISSUE.match(doc.path.parts[2])
            if match:
                memos[f"{match[1]}_{match[2]}"] = doc
    return memos


def _change_evidence(db: sqlite3.Connection, memo: Document, evidence: ChangeEvidence) -> tuple[str, str | None, str]:
    rows = db.execute(
        "SELECT piece_id,text FROM text_pieces WHERE doc_id=? AND page=? ORDER BY order_no",
        (memo.doc_id, evidence.page),
    ).fetchall()
    for piece_id, text in rows:
        if evidence.marker.casefold() in normalize_space(text).casefold():
            return piece_id, REVIEWED_DATES.get(evidence.issue, memo.date), normalize_space(text)
    raise PlanMismatch(f"FR Info {evidence.issue} p. {evidence.page} is missing its change evidence: {evidence.marker}")


def _collect_products(
    db: sqlite3.Connection, docs: list[Document], memos: dict[str, Document]
) -> tuple[dict[str, Product], dict[str, tuple[str, ...]], list[tuple[str, str]]]:
    products: dict[str, Product] = {}
    assets: dict[str, tuple[str, ...]] = {}
    warranties = []
    for kind in ("product_sheet", "dop", "catalogue", "warranty"):
        for doc in (item for item in docs if item.kind == kind):
            category = _category(doc.path)
            if kind == "catalogue":
                for text, heading in db.execute(
                    "SELECT text,heading FROM text_pieces WHERE doc_id=? AND kind='table_row'", (doc.doc_id,)
                ):
                    codes = row_codes(text) if is_link_section(heading) else _catalogue_codes(text)
                    for printed in sorted(codes):
                        code = _canonical_plate(display_code(printed))
                        family, length = split(key(code))
                        if length is not None and family in products:
                            continue
                        products.setdefault(key(code), Product(code, "other", False, doc.doc_id))
                for (text,) in db.execute(
                    "SELECT text FROM text_pieces WHERE doc_id=? AND kind='heading'", (doc.doc_id,)
                ):
                    parts = [display_code(part) for part in re.split(r"\s+/\s+|,\s+", text)]
                    if all(_SKU.fullmatch(part) and "-" in part and re.search(r"\d", part) for part in parts):
                        for code in parts:
                            products.setdefault(key(code), Product(code, "other", False, doc.doc_id))
                if doc.path.name == CATALOGUE:
                    products.setdefault("FIMAGNETSET", Product("FI-Magnetset", "tool", False, doc.doc_id))
            elif kind == "warranty":
                if raw := warranty_metadata(doc.path).product:
                    code = display_code(raw)
                    product = products.setdefault(key(code), Product(code, category, False, doc.doc_id))
                    warranties.append((product.code, doc.doc_id))
                    assets[doc.doc_id] = (product.code,)
            elif asset_code := _asset_code(doc):
                asset_code = _canonical_plate(asset_code)
                product = products.setdefault(
                    key(asset_code), Product(asset_code, category, kind == "product_sheet", doc.doc_id)
                )
                assets[doc.doc_id] = (product.code,)
    for change in CHANGES:
        memo = memos.get(change.issue)
        if memo:
            for code in change.codes:
                products.setdefault(key(code), Product(code, "other", False, memo.doc_id))
    return products, assets, warranties


def _aliases(
    products: dict[str, Product], memos: dict[str, Document], docs: list[Document]
) -> set[tuple[str, str, str]]:
    rows = set()
    for issue, alias, target in FR_ALIASES:
        if issue in memos and key(target) in products:
            rows.add((alias, products[key(target)].code, memos[issue].doc_id))
    if plate := products.get(key(_PLATE)):
        for doc in docs:
            if doc.kind == "product_sheet" and key(_asset_code(doc) or "") == key(_BRANDED_PLATE):
                rows.add((_BRANDED_PLATE, plate.code, doc.doc_id))
    # Preserve the known short model identifier of an explicitly named private-label product.
    for product in products.values():
        if product.sheet and product.code.startswith(("Sarnafast ", "Sarnabar ")):
            short = product.code.split()[-1]
            if key(short) not in products:
                rows.add((short, product.code, product.document))
    return rows


def _assign_codes(
    db: sqlite3.Connection, docs: list[Document], assets: dict[str, tuple[str, ...]], matcher: CodeMatcher
) -> int:
    by_doc: dict[str, set[str]] = defaultdict(set)
    photos = {doc.doc_id: doc.codes for doc in docs if doc.kind == "image"}
    updates = []
    catalogues = {doc.doc_id for doc in docs if doc.kind == "catalogue"}
    for piece, doc_id, kind, heading, text in db.execute("SELECT piece_id,doc_id,kind,heading,text FROM text_pieces"):
        found = set(matcher.mentioned(text))
        if doc_id in catalogues and is_link_section(heading) and kind in {"table", "table_row"}:
            printed = row_codes(text) if kind == "table_row" else table_codes(text)
            if printed:
                found = set()
                for raw in printed:
                    code = _canonical_plate(display_code(raw))
                    matched = matcher.match_code(code)
                    found.update(matched.codes if matched.status == "exact" else (code,))
        if doc_id in photos:
            for raw in photos[doc_id]:
                result = matcher.match_code(raw)
                if result.status == "exact":
                    found.update(result.codes)
                else:
                    found.add(display_code(raw))
        by_doc[doc_id].update(found)
        updates.append((json.dumps(sorted(found), ensure_ascii=False), piece))
    db.executemany("UPDATE text_pieces SET product_codes=? WHERE piece_id=?", updates)
    db.executemany(
        "UPDATE documents SET product_codes=? WHERE doc_id=?",
        [
            (json.dumps(assets.get(doc.doc_id, tuple(sorted(by_doc[doc.doc_id]))), ensure_ascii=False), doc.doc_id)
            for doc in docs
        ],
    )
    return sum(raw != "[]" for raw, _ in updates)


def _restore_catalogue(db: sqlite3.Connection, root: Path, docs: list[Document]) -> int:
    source = next((doc for doc in docs if doc.path.name == CATALOGUE), None)
    if source is None:
        return 0
    pdf = (root / source.path).resolve(strict=True)
    if not pdf.is_relative_to(root) or pdf.relative_to(root).parts[:2] != ("Catalogues", "DE"):
        raise PlanMismatch("The evidence catalogue resolves outside the approved German catalogue folder.")
    (sha,) = db.execute("SELECT sha256 FROM documents WHERE doc_id=?", (source.doc_id,)).fetchone()
    evidence = recover_catalogue(pdf, sha)
    pages = {
        p: lang
        for p, lang in db.execute(
            "SELECT page,language FROM pages WHERE doc_id=? AND decision='read'", (source.doc_id,)
        )
    }
    if any(item.page not in pages for item in evidence):
        raise PlanMismatch("Catalogue recovery includes a page outside the approved manifest.")
    prefix = f"{source.doc_id}_pdf_catalogue5_"
    (last,) = db.execute(
        "SELECT coalesce(max(order_no),0) FROM text_pieces WHERE doc_id=? AND substr(piece_id,1,?)<>?",
        (source.doc_id, len(prefix), prefix),
    ).fetchone()
    for i, item in enumerate(evidence, 1):
        db.execute(
            """
            INSERT INTO text_pieces (piece_id,doc_id,page,location,bbox,order_no,kind,heading,text,language,read_by)
            VALUES (?,?,?,NULL,?,?,?,?,?,?,'pdfplumber')
            ON CONFLICT(piece_id) DO UPDATE SET bbox=excluded.bbox, order_no=excluded.order_no,
                kind=excluded.kind, heading=excluded.heading, text=excluded.text, language=excluded.language
            """,
            (
                f"{prefix}{item.page}_{i}",
                source.doc_id,
                item.page,
                json.dumps(item.bbox),
                last + i,
                item.kind,
                item.heading,
                item.text,
                pages[item.page] or "DE",
            ),
        )
    # Reinsert narrow source excerpts at their page positions while keeping the reader's
    # order for existing prose and tables, including multi-column pages.
    ordered: dict[int, list[tuple[str, float]]] = defaultdict(list)
    inserts: dict[int, list[tuple[str, float]]] = defaultdict(list)
    for piece, page, box in db.execute(
        "SELECT piece_id,page,bbox FROM text_pieces WHERE doc_id=? ORDER BY page,order_no,piece_id",
        (source.doc_id,),
    ):
        into = inserts if piece.startswith(prefix) else ordered
        into[page].append((piece, json.loads(box)[1] if box else float("inf")))
    positions = []
    for page, pieces in sorted(ordered.items()):
        supplemental = iter(sorted(inserts[page], key=lambda item: item[1]))
        pending = next(supplemental, None)
        for piece, top in pieces:
            while pending is not None and pending[1] <= top:
                positions.append(pending[0])
                pending = next(supplemental, None)
            positions.append(piece)
        if pending is not None:
            positions.append(pending[0])
            positions.extend(piece for piece, _ in supplemental)
    db.executemany(
        "UPDATE text_pieces SET order_no=? WHERE piece_id=?",
        enumerate(positions, 1),
    )
    return len(evidence)


def build_products(root: Path, index: Path) -> bool:
    report = index / "reports" / "phase5.md"
    if not (index / "sfs.sqlite").is_file():
        raise PlanMismatch("The approved SQLite database is required.")
    candidates = []
    with closing(open_index(index / "sfs.sqlite")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        docs = _documents(db)
        memos = _fr_memos(docs)
        if not docs or not memos:
            raise PlanMismatch("Phase 5 requires the approved documents and extracted FR Info pieces.")
        restored = _restore_catalogue(db, root.resolve(), docs)
        products, assets, warranties = _collect_products(db, docs, memos)
        aliases = _aliases(products, memos, docs)
        matcher = CodeMatcher((p.code for p in products.values()), ((a, c) for a, c, _ in aliases))
        for evidence in CHANGES:
            memo = memos.get(evidence.issue)
            if memo is None:
                raise PlanMismatch(f"Required product change memo is absent: FR Info {evidence.issue}")
            piece, date, excerpt = _change_evidence(db, memo, evidence)
            for code in evidence.codes:
                canonical = products[key(code)].code
                candidates.append((canonical, evidence, memo, piece, date, excerpt))
        db.executemany(
            """
            INSERT INTO products(product_code,category,has_product_sheet,source_doc_id) VALUES(?,?,?,?)
            ON CONFLICT(product_code) DO UPDATE SET category=excluded.category,
                has_product_sheet=excluded.has_product_sheet,source_doc_id=excluded.source_doc_id
            """,
            ((p.code, p.category, int(p.sheet), p.document) for p in products.values()),
        )
        db.executemany(
            "INSERT OR IGNORE INTO product_aliases(alias,product_code,source_doc_id) VALUES(?,?,?)", sorted(aliases)
        )
        if key(_BRANDED_PLATE) not in products and any(key(alias) == key(_BRANDED_PLATE) for alias, _, _ in aliases):
            db.execute("DELETE FROM products WHERE product_code=?", (_BRANDED_PLATE,))
        db.executemany(
            """
            INSERT INTO product_changes(product_code,change,detail,change_date,source_doc_id,checked_by_hand)
            VALUES(?,?,?,?,?,1)
            ON CONFLICT(product_code,change,source_doc_id) DO UPDATE SET
                checked_by_hand=excluded.checked_by_hand,detail=excluded.detail,change_date=excluded.change_date
            """,
            ((code, ev.change, ev.detail, date, memo.doc_id) for code, ev, memo, _, date, _ in candidates),
        )
        db.executemany(
            "UPDATE documents SET doc_date=?,date_source='content' WHERE doc_id=?",
            [(date, memos[issue].doc_id) for issue, date in REVIEWED_DATES.items()],
        )
        db.executemany("UPDATE warranties SET product_code=? WHERE doc_id=?", warranties)
        tagged = _assign_codes(db, docs, assets, matcher)
        pending = db.execute("SELECT count(*) FROM product_changes WHERE checked_by_hand=0").fetchone()[0]
    origins = Counter(next(doc.kind for doc in docs if doc.doc_id == p.document) for p in products.values())
    report.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Phase 5 — Product codes and change review",
        "",
        "The shared matcher extends the core pipeline's implementation from `origin/feat/core-pipeline` at `4df4fbd`.",
        "",
        f"- {len(products)} product codes from {', '.join(f'{n} {kind}' for kind, n in sorted(origins.items()))}.",
        f"- {len(aliases)} source-backed alias mappings and {tagged:,} text pieces with product tags.",
        f"- {len(candidates)} approved changes from {len({ev.issue for ev in CHANGES})} circulars. "
        f"{pending} database rows await hand review.",
        f"- {restored} cited catalogue pieces recovered from the German PDF's digital text layer, with page geometry.",
        "- The overview and tools-and-accessories bundle retain their citations as multi-product documents.",
        "- The 2015/003 Sika list identifies branded codes. It supplies no explicit crosswalk to different SFS SKUs.",
        "",
        "## Approved product changes",
        "",
    ]
    for code, evidence, memo, piece, date, excerpt in candidates:
        lines.append(
            f"- **{code}** · {evidence.change} · {evidence.detail} "
            f"`{memo.path}` p. {evidence.page} · {date or 'date not recorded'} · `{piece}` · “{excerpt}”"
        )
    _write(report, "\n".join([*lines, ""]))
    return True
