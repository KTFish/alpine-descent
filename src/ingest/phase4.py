"""Store citeable PDF pieces from the approved compute-node artifacts."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath

import pdfplumber
from pydantic import BaseModel, TypeAdapter
from src.ingest.catalogue_columns import is_link_section, linked_columns
from src.ingest.catalogue_evidence import CATALOGUE, recover_plate_selection, recover_substrate_index
from src.ingest.db import open_index
from src.ingest.hardboard import matrix_for
from src.ingest.manifest import _write, normalize_space
from src.ingest.metadata import PlanMismatch
from src.ingest.pdf_tables import Bbox, TableRows, catalogue_marks, tables_disagree
from src.ingest.pdf_text_repair import repair_text
from src.ingest.phase4_review import TablePage, render_table_sample
from src.ingest.pieces import OcrCell, Piece
from src.ingest.repeated_pdf import RepeatedLine, read_repeated_lines, repeated_pattern
from src.ingest.reviewed_tables import corrected_tables, corrected_text, overview_row
from src.ingest.table_headers import with_table_headers
from src.ingest.warranty_pieces import read_warranty_quote

_SHA256 = re.compile(r"[0-9a-f]{64}")
_RANGE = re.compile(r"([1-9]\d*)(?:-([1-9]\d*))?")
_ETA = PurePosixPath("ETA/ETA 23-0859-v2-2026-04-14.pdf")
_BS = PurePosixPath("Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf")
_OCR = TypeAdapter(dict[int, list[OcrCell]])
_BLANK = "not stated"
_DIGITAL_FOLDERS = {"Catalogues", "Product Sheets"}
_BULLETS = {"●", "·"}
_OCR_LABELS = {"sfs", "roofcalculator", "tm", "intec", "notice"}
_ETA_34_HEADING = (
    "Annex 2",
    "Table 2: Characteristic pull-out values of fasteners acc. EAD 030351-00-0402 Figure 3 "
    "for non-metallic substrates [kN]",
)
_ETA_34_HEADER = [
    "Fastener",
    "Timber / OSB/3³⁾ 18 mm",
    "Timber / C24⁴⁾ 22 mm",
    "Timber / Plywood⁵⁾ 18 mm",
    "Timber / SD min⁶⁾ [mm]",
    "Concrete (EN 206-1) / C12/15",
    "Concrete (EN 206-1) / C20/25",
    "Concrete (EN 206-1) / C25/30",
    "Concrete (EN 206-1) / SD min⁶⁾ [mm]",
    "Concrete (EN 206-1) / Pre-drill Ø [mm]",
    "Aerated concrete (EN 12602) / Density 450 kg/m³",
    "Aerated concrete (EN 12602) / Density 550 kg/m³",
    "Aerated concrete (EN 12602) / Density 600 kg/m³",
    "Aerated concrete (EN 12602) / SD min⁶⁾ [mm]",
    "Pumice Panel (EN 1520) / LAC 6, D 1,0",
    "Pumice Panel (EN 1520) / SD min⁶⁾ [mm]",
    "Pumice Panel (EN 1520) / Pre-drill Ø [mm]",
]


class ReviewPage(BaseModel):
    page: int
    review_required: bool
    manual_csv: str | None
    selected: list[TableRows]
    pdfplumber: list[TableRows]
    docling: list[TableRows]


class NodeReview(BaseModel):
    path: str
    pages: list[ReviewPage]
    text_pieces: list[Piece]


@dataclass(frozen=True)
class Source:
    doc_id: str
    path: PurePosixPath
    sha256: str
    pages: dict[int, str | None]
    repeated: dict[str, tuple[int, int]]
    template: bool


@dataclass(frozen=True)
class PdfPiece:
    key: str
    page: int
    bbox: Bbox
    kind: str
    text: str
    read_by: str
    heading: str | None = None
    location: str | None = None


@dataclass
class Summary:
    inputs: Counter[str] = field(default_factory=Counter)
    kinds: Counter[str] = field(default_factory=Counter)
    withheld: list[str] = field(default_factory=list)
    disagreements: list[str] = field(default_factory=list)
    folder_kinds: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    table_pages: dict[str, list[TablePage]] = field(default_factory=lambda: defaultdict(list))
    rendered: int = 0
    replacements: Counter[str] = field(default_factory=Counter)
    missing_pieces: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    trap: str = "BS-6,1 product-range page is absent from the approved inputs."


def _numbers(value: str) -> list[int]:
    numbers: list[int] = []
    for segment in value.split(";"):
        match = _RANGE.fullmatch(segment)
        if match is None or int(match[2] or match[1]) < int(match[1]):
            raise PlanMismatch(f"Invalid selected PDF page range: {value}")
        numbers.extend(range(int(match[1]), int(match[2] or match[1]) + 1))
    return numbers


def _source_rows(db: sqlite3.Connection, manifest: Path) -> list[Source]:
    pages: dict[str, dict[int, str | None]] = defaultdict(dict)
    for doc_id, page, language in db.execute(
        """
        SELECT p.doc_id, p.page, coalesce(p.language, d.language)
        FROM pages p JOIN documents d USING (doc_id) WHERE p.decision='read'
        ORDER BY p.doc_id, p.page
        """
    ):
        pages[doc_id][page] = language
    repeated: dict[str, dict[str, tuple[int, int]]] = defaultdict(dict)
    for doc_id, digest, first, count in db.execute(
        "SELECT doc_id,line_sha256,first_page,page_count FROM repeated_lines"
    ):
        repeated[doc_id][digest] = (first, count)
    templates = {row[0] for row in db.execute("SELECT example_doc_id FROM warranty_templates")}
    sources = []
    seen: set[str] = set()
    with manifest.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            sha256 = row["sha256"]
            rel = row["path"]
            path = PurePosixPath(rel)
            doc = db.execute("SELECT doc_id, path_decisions FROM documents WHERE sha256=?", (sha256,)).fetchone()
            if (
                not _SHA256.fullmatch(sha256)
                or not doc
                or path.as_posix() != rel
                or path.is_absolute()
                or path.suffix.lower() != ".pdf"
                or any(part.casefold() in {"..", "practice_set"} or "\\" in part for part in path.parts)
                or path.name.casefold().startswith("sfs_test_set_5.")
                or json.loads(doc[1]).get(rel, {}).get("status") != "read"
                or doc[0] in seen
                or list(pages.get(doc[0], {})) != _numbers(row["page_range"])
            ):
                raise PlanMismatch(f"PDF manifest and approved SQLite page decisions disagree: {rel}")
            doc_id = doc[0]
            seen.add(doc_id)
            sources.append(Source(doc_id, path, sha256, pages[doc_id], repeated[doc_id], doc_id in templates))
    if not sources or seen != pages.keys():
        raise PlanMismatch("The PDF manifest is empty or omits selected SQLite documents.")
    return sources


def _read_node(source: Source, parsed: Path) -> tuple[NodeReview, dict[int, tuple[float, float]]]:
    review = NodeReview.model_validate_json((parsed / f"{source.sha256}.review.json").read_bytes())
    document = json.loads((parsed / f"{source.sha256}.json").read_bytes())
    ocr = _OCR.validate_json((parsed / f"{source.sha256}.ocr.json").read_bytes())
    sizes = {int(page): (obj["size"]["width"], obj["size"]["height"]) for page, obj in document["pages"].items()}
    if (
        review.path != source.path.as_posix()
        or sorted(sizes) != list(source.pages)
        or sorted(ocr) != list(source.pages)
        or [page.page for page in review.pages] != list(source.pages)
        or any(piece.page not in source.pages for piece in review.text_pieces)
    ):
        raise PlanMismatch(f"Compute-node artifacts disagree with approved pages or path: {source.path}")
    return review, sizes


def _bounds(boxes: list[Bbox]) -> Bbox:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _folder(path: PurePosixPath) -> str:
    return "/".join(path.parts[:2]) if path.parts[0] == "Catalogues" else path.parts[0]


def _manual_table(path: PurePosixPath, page: ReviewPage, reports: Path, size: tuple[float, float]) -> TableRows | None:
    matrix = matrix_for(path, page.page)
    if matrix is None or page.manual_csv != f"reports/phase2-hardboard/{matrix.slug}.csv":
        raise PlanMismatch(f"Unexpected manual worksheet for {path} p. {page.page}: {page.manual_csv}")
    worksheet = reports / "phase2-hardboard" / f"{matrix.slug}.csv"
    if not worksheet.is_file():
        return None
    with worksheet.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    columns = ["read_by", "Fastening system", "Membrane", "Fastener material", *matrix.cases]
    if (
        not rows
        or rows[0] != columns
        or len(rows) != 13
        or any(len(row) != len(columns) or row[0] != "manual" or not all(row[1:4]) for row in rows[1:])
    ):
        raise PlanMismatch(f"Manual worksheet shape changed: {worksheet.name}")
    if any(not value.strip() for row in rows[1:] for value in row[4:]):
        return None
    candidates = page.docling or page.pdfplumber
    box = _bounds([table.bbox for table in candidates]) if candidates else (0, 0, *size)
    heading = candidates[0].heading_path if candidates else ()
    return TableRows(box, [row[1:] for row in rows], "manual", 1, heading)


def _choose_tables(
    source: Source, page: ReviewPage, reports: Path, size: tuple[float, float]
) -> tuple[list[TableRows], str | None]:
    if page.manual_csv:
        manual = _manual_table(source.path, page, reports, size)
        return ([manual], None) if manual else ([], f"incomplete manual worksheet ({page.manual_csv})")
    if source.path == _ETA and page.page == 33:
        return [], "ETA Annex 2 OCR row placement differs between runs"
    if source.path.parts[0] in _DIGITAL_FOLDERS:
        selected = page.pdfplumber or page.docling
    else:
        selected = page.docling or page.pdfplumber
    if source.path == _ETA and page.page == 34:
        if (
            len(selected) != 1
            or selected[0].header_rows != 2
            or any(len(row) != len(_ETA_34_HEADER) for row in selected[0].rows)
        ):
            raise PlanMismatch("ETA p. 34 no longer matches the two-row, 17-column Table 2 reference.")
        table = selected[0]
        selected = [replace(table, rows=[_ETA_34_HEADER, *table.rows[2:]], header_rows=1, heading_path=_ETA_34_HEADING)]
    corrected = corrected_tables(source.path, page.page, selected)
    return [
        part
        for table in corrected
        for part in with_table_headers(
            table,
            declaration=source.path.parts[0] == "DoPs",
            peers=tuple(page.docling if table.read_by == "pdfplumber" else page.pdfplumber),
        )
    ], None


def _table_pieces(page: int, index: int, table: TableRows) -> list[PdfPiece]:
    rows = [[normalize_space(catalogue_marks(value)) or _BLANK for value in row] for row in table.rows]
    if not rows:
        return []
    header = rows[: table.header_rows]
    width = max(map(len, rows))
    labels = []
    for col in range(width):
        parts = dict.fromkeys(row[col] for row in header if col < len(row) and row[col] != _BLANK)
        labels.append(" / ".join(parts))
    label_counts = Counter(labels)
    loc = f"table={index}"
    key = f"p{page}_table{index}"
    heading = " > ".join(table.heading_path) or None
    whole = "\n".join(" | ".join(row) for row in rows)
    result = [PdfPiece(key, page, table.bbox, "table", whole, table.read_by, heading, loc)]
    for i, row in enumerate(rows[table.header_rows :], table.header_rows + 1):
        if all(value == _BLANK for value in row):
            continue
        fields = []
        for col in range(width):
            value = row[col] if col < len(row) else _BLANK
            label = labels[col]
            if not label:
                label = f"Unlabelled field {col + 1}" if any(labels) else f"Column {col + 1}"
            elif label_counts[label] > 1:
                label = f"{label} (column {col + 1})"
            fields.append(f"{label}: {value}")
        result.append(
            PdfPiece(
                f"{key}_r{i}",
                page,
                table.row_bboxes[i - table.header_rows - 1] if table.row_bboxes else table.bbox,
                "table_row",
                overview_row(table, row) or " | ".join(fields),
                table.read_by,
                heading,
                f"{loc};row={i}",
            )
        )
    return result


def _bs_trap(tables: list[TableRows]) -> bool:
    pack_sizes: dict[str, str] = {}
    for table in tables:
        if not table.rows or "Product code" not in table.rows[0] or "PU" not in table.rows[0]:
            continue
        code, unit = table.rows[0].index("Product code"), table.rows[0].index("PU")
        pack_sizes.update((row[code], row[unit]) for row in table.rows[1:] if max(code, unit) < len(row))
    return pack_sizes.get("BS-6,1×300") == "500" and all(
        pack_sizes.get(f"BS-6,1×{length}") == "1000" for length in (35, 50, 60, 70)
    )


def _repeat_pieces(
    lines: list[RepeatedLine],
    texts: dict[int, list[Piece]],
) -> tuple[list[PdfPiece], set[str]]:
    pieces = []
    retained: set[str] = set()
    for line in lines:
        box = line.bbox
        reader = "pdfplumber"
        heading = None
        if box is None:
            match = next(
                (item for item in texts[line.page] if normalize_space(item.text) == line.text),
                None,
            )
            if match is not None:
                box, reader, heading = match.bbox, match.read_by, match.heading or None
        if box is not None:
            retained.add(line.text)
            pieces.append(
                PdfPiece(
                    f"p{line.page}_repeat{line.digest}",
                    line.page,
                    box,
                    "repeated_text",
                    line.text,
                    reader,
                    heading,
                    f"on {line.count} source pages",
                )
            )
    return pieces, retained


def _ocr_label(piece: Piece) -> str | None:
    key = "".join(piece.text.casefold().split())
    return key if piece.read_by == "docling_ocr" and key in _OCR_LABELS else None


def _clean_node(items: list[Piece], pages: int, stats: Summary) -> list[Piece]:
    label_pages: dict[str, set[int]] = defaultdict(set)
    for item in items:
        if label := _ocr_label(item):
            label_pages[label].add(item.page)
    repeats = {label for label, found in label_pages.items() if len(found) >= 3 and len(found) * 2 > pages}
    seen = set()
    cleaned = []
    previous_bullet: Piece | None = None
    for item in items:
        if item.text.strip() in _BULLETS:
            stats.inputs["standalone bullet pieces removed"] += 1
            previous_bullet = item
            continue
        marker, previous_bullet = previous_bullet, None
        if (
            marker is not None
            and item.kind == "list_item"
            and item.page == marker.page
            and item.heading_path == marker.heading_path
            and abs(item.bbox[1] - marker.bbox[1]) <= 20
            and marker.bbox[0] <= item.bbox[0] <= marker.bbox[2] + 25
        ):
            prefix = "" if item.text.lstrip().startswith(("●", "·", "•", "▪", "*")) else marker.text.strip() + " "
            item = replace(
                item,
                text=prefix + item.text,
                bbox=_bounds([marker.bbox, item.bbox]),
                read_by="docling_ocr" if marker.read_by == "docling_ocr" else item.read_by,
            )
            stats.inputs["bullet markers attached to a list item"] += 1
        label = _ocr_label(item)
        if label in repeats:
            if label in seen:
                stats.inputs["repeated OCR copies removed"] += 1
                continue
            seen.add(label)
            item = replace(item, kind="repeated_text")
        cleaned.append(item)
    return cleaned


def _page_text(items: list[Piece], source: Source, repeated: set[str], stats: Summary) -> list[PdfPiece]:
    result = []
    longer = [repeated_pattern(text) for text in sorted(repeated) if len(text) >= 40]
    for item in items:
        key = f"p{item.page}_text{item.order_no}"
        kind = {"text": "paragraph", "section_header": "heading"}.get(item.kind, item.kind)
        if source.template and kind != "repeated_text":
            kind = "warranty_template"
        text = "\n".join(line for line in item.text.split("\n") if normalize_space(line) not in repeated)
        for pattern in longer:
            text = pattern.sub("", text)
        if text != item.text:
            stats.inputs["node pieces with repeated lines removed"] += 1
            text = text.strip()
        if not text:
            continue
        if source.path.parts[0] == "Catalogues":
            text = catalogue_marks(text)
        result.append(PdfPiece(key, item.page, item.bbox, kind, text, item.read_by, item.heading or None))
    return result


def _store(db: sqlite3.Connection, source: Source, pieces: list[PdfPiece], stats: Summary, start: int = 1) -> None:
    for order, piece in enumerate(pieces, start):
        piece_id = f"{source.doc_id}_pdf_{piece.key}"
        db.execute(
            """
            INSERT INTO text_pieces (
                piece_id, doc_id, page, location, bbox, order_no, kind, heading, text, language, read_by, product_codes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    coalesce((SELECT product_codes FROM phase4_previous_codes WHERE piece_id=? AND text=?), '[]'))
            """,
            (
                piece_id,
                source.doc_id,
                piece.page,
                piece.location,
                json.dumps(piece.bbox),
                order,
                piece.kind,
                piece.heading,
                piece.text,
                "EN" if piece.kind == "warranty_line" else source.pages.get(piece.page),
                piece.read_by,
                piece_id,
                piece.text,
            ),
        )
        stats.kinds[piece.kind] += 1
        stats.folder_kinds[_folder(source.path)][piece.kind] += 1
        if "\ufffd" in piece.text:
            stats.replacements[f"{source.path} p. {piece.page}"] += 1


def _catalogue_columns(
    source: Source,
    root: Path,
    review: NodeReview,
    reports: Path,
    sizes: dict[int, tuple[float, float]],
    stats: Summary,
) -> dict[int, list[TableRows]]:
    if source.path.parts[0] != "Catalogues":
        return {}
    tables = {}
    for page in review.pages:
        special = source.path.name == CATALOGUE and page.page in {12, 203}
        if special or any(is_link_section(" > ".join(t.heading_path)) for t in (*page.pdfplumber, *page.docling)):
            chosen, _ = _choose_tables(source, page, reports, sizes[page.page])
            if special or any(is_link_section(" > ".join(t.heading_path)) for t in chosen):
                tables[page.page] = chosen
    if not tables:
        return tables
    native = (root / source.path).resolve(strict=True)
    if not native.is_relative_to(root):
        raise PlanMismatch("The catalogue source resolves outside the approved corpus.")
    with ExitStack() as stack:
        stream = stack.enter_context(native.open("rb"))
        if hashlib.file_digest(stream, "sha256").hexdigest() != source.sha256:
            raise PlanMismatch("A catalogue differs from its approved fingerprint.")
        stream.seek(0)
        pdf = stack.enter_context(pdfplumber.open(stream, pages=sorted(tables)))
        for printed_page in pdf.pages:
            n = printed_page.page_number
            if source.path.name == CATALOGUE and n == 12:
                tables[n] = [recover_substrate_index(native, source.sha256)]
            elif source.path.name == CATALOGUE and n == 203:
                tables[n] = recover_plate_selection(printed_page, tables[n])
            else:
                restored = [
                    linked_columns(printed_page, table, german_continuation=source.path.name == CATALOGUE and n == 97)
                    for table in tables[n]
                ]
                stats.inputs["Catalogue link columns recovered"] += sum(item is not None for item in restored)
                tables[n] = [new or old for old, new in zip(tables[n], restored, strict=True)]
    return tables


def _pdf_pieces(source: Source, root: Path, parsed: Path, reports: Path, stats: Summary) -> list[PdfPiece]:
    review, sizes = _read_node(source, parsed)
    stats.inputs["PDF artifacts"] += 1
    stats.inputs["approved pages"] += len(source.pages)
    samples = stats.table_pages[_folder(source.path)]
    reviewed_text = corrected_text(root, source.path, source.sha256, review.text_pieces)
    if source.path.name == CATALOGUE:
        reviewed_text = [
            piece
            for piece in reviewed_text
            if not (piece.page == 203 and piece.kind in {"paragraph", "text"} and piece.text == "咖咖")
        ]
    raw_text, repaired = repair_text(root, source.path, source.sha256, reviewed_text)
    stats.inputs["replacement-character pieces recovered from digital text"] += repaired
    texts: dict[int, list[Piece]] = defaultdict(list)
    for item in _clean_node(raw_text, len(source.pages), stats):
        if source.path == _ETA and item.page == 34:
            item = replace(item, heading_path=_ETA_34_HEADING, heading=" > ".join(_ETA_34_HEADING))
        texts[item.page].append(item)
    page_tables: dict[int, list[PdfPiece]] = defaultdict(list)
    native_tables = _catalogue_columns(source, root, review, reports, sizes, stats)
    for page in review.pages:
        number = page.page
        tables, reason = _choose_tables(source, page, reports, sizes[number])
        tables = native_tables.get(number, tables)
        if tables_disagree(page.pdfplumber, page.docling):
            stats.disagreements.append(
                f"`{source.path}` p. {number} — {len(page.pdfplumber)} pdfplumber / {len(page.docling)} Docling "
                f"candidates, {'held' if reason else ', '.join(sorted({table.read_by for table in tables}))}"
            )
        if reason:
            stats.withheld.append(f"`{source.path}` p. {number} — {reason}")
        if tables:
            samples.append(TablePage(source.path, source.sha256, number, tables))
        stats.inputs["tables stored"] += len(tables)
        if source.path == _BS and number == 2:
            if _bs_trap(tables):
                stats.trap = "Passed on the selected table. PU 500 at 300 mm and PU 1000 at 35–70 mm."
            elif _bs_trap(page.pdfplumber) and reason:
                stats.trap = (
                    "The pdfplumber candidate passes, with PU 500 at 300 mm and PU 1000 at 35–70 mm. "
                    "The SQLite table check awaits the page 2 table decision."
                )
            else:
                stats.trap = "Failed. The selected BS-6,1 table does not contain the expected PU values."
        page_tables[number] = [piece for i, table in enumerate(tables, 1) for piece in _table_pieces(number, i, table)]

    repeats = read_repeated_lines(root, source.path, source.sha256, source.pages, source.repeated)
    repeat_pieces, repeated_texts = _repeat_pieces(repeats, texts)
    stats.inputs["repeated lines with citations"] += len(repeat_pieces)
    stats.inputs["repeat hashes without a citable match"] += len(source.repeated) - len(repeat_pieces)
    supplemental: dict[int, list[PdfPiece]] = defaultdict(list)
    for repeat_piece in repeat_pieces:
        supplemental[repeat_piece.page].append(repeat_piece)
    pieces: list[PdfPiece] = []
    for number in source.pages:
        page_text = _page_text(texts[number], source, repeated_texts, stats)
        additions = page_tables[number] + supplemental[number]
        # Interleave tables with node reading order without sorting the node's text columns.
        pending = iter(sorted(additions, key=lambda piece: (piece.bbox[1], piece.bbox[0])))
        table_piece = next(pending, None)
        for text_piece in page_text:
            while table_piece is not None and table_piece.bbox[1] <= text_piece.bbox[1]:
                pieces.append(table_piece)
                table_piece = next(pending, None)
            pieces.append(text_piece)
        if table_piece is not None:
            pieces.append(table_piece)
            pieces.extend(pending)
        if not page_text and not additions:
            stats.missing_pieces.append(f"`{source.path}` p. {number}")
    return pieces


def _warranty_lines(db: sqlite3.Connection, root: Path, sources: dict[str, Source], stats: Summary) -> None:
    for doc_id, sha256, paths, product, years, edition in db.execute(
        """
        SELECT doc_id,d.sha256,d.file_paths,w.product_code,w.years,w.edition_date
        FROM warranties w JOIN documents d USING (doc_id) ORDER BY doc_id
        """
    ):
        relative = PurePosixPath(json.loads(paths)[0])
        if (
            not _SHA256.fullmatch(sha256)
            or relative.parts[0] != "Warranties"
            or relative.suffix.lower() != ".pdf"
            or any(part.casefold() in {"..", "practice_set"} or "\\" in part for part in relative.parts)
            or relative.name.casefold().startswith("sfs_test_set_5.")
        ):
            raise PlanMismatch(f"Unapproved warranty source: {relative}")
        stats.inputs["warranty inputs"] += 1
        try:
            quote = read_warranty_quote(root, relative, sha256, product, years, edition)
        except (OSError, ValueError) as exc:
            if isinstance(exc, PlanMismatch):
                raise
            stats.errors.append(f"`{relative}` p. 1 — {exc}")
            continue
        source = sources.get(doc_id, Source(doc_id, relative, sha256, {}, {}, False))
        piece = PdfPiece(
            "p1_warranty",
            1,
            quote.bbox,
            "warranty_line",
            quote.scope + "\n\n" + quote.term,
            "pdfplumber",
            "Warranty scope and term",
            "scope and term",
        )
        (order,) = db.execute(
            "SELECT coalesce(max(order_no), 0) + 1 FROM text_pieces WHERE doc_id=?", (doc_id,)
        ).fetchone()
        _store(db, source, [piece], stats, order)


def _write_report(reports: Path, summary: Summary) -> None:
    _write(
        reports / "phase4-table-disagreements.md",
        "# Phase 4 table disagreements\n\n"
        f"{len(summary.disagreements):,} pages have different pdfplumber and Docling candidates.\n\n"
        + "\n".join(f"- {item}" for item in summary.disagreements)
        + "\n",
    )
    lines = [
        "# Phase 4 — PDF pieces and cleaning",
        "",
        "The approved compute-node JSON, OCR evidence and review sidecars are the PDF reference.",
        "",
        "## Counts",
        "",
        *(f"- {key.capitalize()} — {value:,}" for key, value in sorted(summary.inputs.items())),
        "",
        "### Pieces stored in SQLite",
        "",
        *(f"- `{key}` — {value:,}" for key, value in sorted(summary.kinds.items())),
        "",
        "### Tables by folder",
        "",
        "| Folder | Tables | Table rows | Pages with selected tables | Random sample pages |",
        "|---|---:|---:|---:|---:|",
        *(
            f"| {folder} | {counts['table']:,} | {counts['table_row']:,} | "
            f"{len(summary.table_pages[folder]):,} | {min(2, len(summary.table_pages[folder]))} |"
            for folder, counts in sorted(summary.folder_kinds.items())
        ),
        "",
        f"[Side-by-side sample of {summary.rendered} PDF pages](phase4-table-sample.html)",
        "",
        "## BS-6,1 pack-unit check",
        "",
        summary.trap,
        "",
        "## Review and extraction issues",
        "",
        f"- Table pages held — {len(summary.withheld):,}.",
        f"- Extractor disagreements — {len(summary.disagreements):,}. "
        "[Disagreement list](phase4-table-disagreements.md)",
        f"- Selected pages without an independently usable piece — {len(summary.missing_pieces):,}.",
        f"- Stored pieces with U+FFFD — {summary.replacements.total():,}.",
        f"- Source extraction errors — {len(summary.errors):,}.",
        "",
        "Product Sheets and the German, French and Italian Catalogues prefer pdfplumber. All other folders prefer "
        "Docling. A page with an empty preferred candidate uses the other extractor. Docling text remains eligible "
        "throughout the page, including inside all table boundaries.",
        "",
        "ETA page 34 uses the printed 17-column Table 2 header with the Annex 2 heading path. "
        "The OCR data rows retain the node output and its provenance.",
        "",
        "The previous run reported 612 **Phase 1 digital line hashes without a citable match** "
        "(734 marks minus 122 cited lines). The 612 **standalone OCR bullets** were a separate count "
        "of retained pieces whose text was exactly ●. The equal numbers were coincidental. "
        "The revised bullet count includes both ● and ·, regardless of reader. "
        "Repeated OCR labels require three or more occurrences on distinct pages and a majority of the "
        "document's selected pages. The first citation remains as a repeated line.",
        "",
        "Table row citations use the source table bounds supplied by the selected artifact.",
        "Warranty documents print the first-page scope and term as separate sentences. Each warranty piece stores both "
        "source excerpts in order and cites their own PDF page.",
        "",
        "[Compute-node table and OCR review](phase2-node-full-table-review.md) · "
        "[ETA Annex 2 review](phase2-node-eta-annex.html) · [Manual hardboard worksheets](phase2-hardboard/)",
        "",
        "### U+FFFD by source page",
        "",
        *(f"- {path} — {count:,}" for path, count in sorted(summary.replacements.items())),
        *([] if summary.replacements else ["None."]),
        "",
        "### Extraction errors",
        "",
        *(f"- {entry}" for entry in summary.errors or ["None."]),
        "",
        "### Held table pages",
        "",
        *(f"- {entry}" for entry in summary.withheld or ["None."]),
        "",
        "### Pages without a usable piece",
        "",
        *(f"- {entry}" for entry in summary.missing_pieces or ["None."]),
    ]
    _write(reports / "phase4.md", "\n".join([*lines, ""]))


def build_phase4(root: Path, index: Path, *, parsed: Path | None = None) -> bool:
    reports = index / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    stats = Summary()
    try:
        if not (index / "sfs.sqlite").is_file() or not (index / "manifest.csv").is_file():
            raise PlanMismatch("The approved Phase 1 SQLite database and PDF manifest are required.")
        if not root.is_dir():
            raise PlanMismatch("The SFS corpus root is missing.")
        with closing(open_index(index / "sfs.sqlite")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            sources = _source_rows(db, index / "manifest.csv")
            db.execute(
                """
                CREATE TEMP TABLE phase4_previous_codes (
                    piece_id TEXT PRIMARY KEY, text TEXT NOT NULL, product_codes TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                INSERT INTO phase4_previous_codes
                SELECT piece_id, text, product_codes FROM text_pieces
                WHERE substr(piece_id, 1, length(doc_id) + 5) = doc_id || '_pdf_' AND product_codes <> '[]'
                """
            )
            db.execute("DELETE FROM text_pieces WHERE substr(piece_id, 1, length(doc_id) + 5) = doc_id || '_pdf_'")
            root = root.resolve()
            for source in sources:
                pieces = _pdf_pieces(source, root, parsed or index / "parsed", reports, stats)
                _store(db, source, pieces, stats)
            _warranty_lines(db, root, {source.doc_id: source for source in sources}, stats)
        stats.rendered = render_table_sample(root, reports, stats.table_pages)
    except (OSError, ValueError, KeyError) as exc:
        _write(reports / "phase4.md", f"# Phase 4 — PDF pieces and cleaning\n\n## Stop for review\n\n{exc}\n")
        if isinstance(exc, PlanMismatch):
            raise
        raise PlanMismatch(str(exc)) from exc
    _write_report(reports, stats)
    return not stats.errors and not stats.trap.startswith("Failed.")
