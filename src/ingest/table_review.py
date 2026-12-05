"""Produce phase 2 comparison artifacts and extraction candidates."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable
from contextlib import ExitStack, closing
from dataclasses import asdict, dataclass, field, replace
from html import escape
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import pdfplumber
import pypdfium2  # type: ignore[import-untyped]
from docling_core.types.doc.items.table.table import TableItem
from pydantic import TypeAdapter
from src.ingest.hardboard import matrix_for, save_page_image
from src.ingest.pdf_tables import TableRows, extract_digital_tables, tables_disagree
from src.ingest.pieces import OcrCell, clean_ocr_text, extract_text_pieces, items_with_headings, ocr_cells_in_box

if TYPE_CHECKING:
    from docling_core.types.doc.document import DoclingDocument


@dataclass
class Review:
    sections: list[str] = field(default_factory=list)
    disagreements: list[str] = field(default_factory=list)
    ocr_issues: list[str] = field(default_factory=list)
    digital_count: int = 0
    docling_count: int = 0
    fallback_count: int = 0
    marker_count: int = 0
    piece_count: int = 0


def _html_rows(table: TableRows) -> str:
    rows = []
    for index, row in enumerate(table.rows):
        tag = "th" if index < table.header_rows else "td"
        rows.append("<tr>" + "".join(f"<{tag}>{escape(cell)}</{tag}>" for cell in row) + "</tr>")
    return "<table>" + "".join(rows) + "</table>"


def _docling_tables(
    document: DoclingDocument,
    number: int,
    items: list[tuple[TableItem, tuple[str, ...]]],
    ocr: list[OcrCell],
    *,
    render: bool = True,
) -> tuple[list[TableRows], list[str], Counter[str]]:
    structured = []
    raw_html = []
    unresolved: Counter[str] = Counter()
    height = document.pages[number].size.height
    for item, heading in items:
        for p in item.prov:
            if p.page_no != number:
                continue
            box = p.bbox.to_top_left_origin(height).as_tuple()
            cells = ocr_cells_in_box(ocr, box)
            table_rows = [[cell.text or "not stated" for cell in row] for row in item.data.grid]
            header_rows = 0
            for row in item.data.grid:
                if not any(cell.column_header for cell in row):
                    break
                header_rows += 1
            for cell in item.data.table_cells:
                cell_ocr = (
                    ocr_cells_in_box(cells, cell.bbox.to_top_left_origin(height).as_tuple()) if cell.bbox else cells
                )
                ocr_chars = {char for source in cell_ocr for char in source.text}
                _, _, issues = clean_ocr_text(cell.text, list_item=False, ocr_characters=ocr_chars)
                unresolved.update(issues)
            structured.append(TableRows(box, table_rows, "docling_ocr" if cells else "docling", header_rows, heading))
            if render:
                raw_html.append(item.export_to_html(doc=document))
            break
    return structured, raw_html, unresolved


def review_sample(
    path: PurePosixPath,
    source: Path,
    document: DoclingDocument,
    pages: Iterable[int],
    images: Path | None,
    artifact: str,
    ocr_path: Path,
    output_path: Path,
) -> Review:
    review = Review()
    ocr = TypeAdapter(dict[int, list[OcrCell]]).validate_json(ocr_path.read_text(encoding="utf-8"))
    pieces, review.marker_count, review.ocr_issues = extract_text_pieces(document, path, ocr)
    review.piece_count = len(pieces)
    table_items = [
        (item, heading) for item, heading in items_with_headings(document, path) if isinstance(item, TableItem)
    ]
    candidates = []
    with ExitStack() as stack:
        pdf = stack.enter_context(closing(pypdfium2.PdfDocument(source))) if images is not None else None
        digital_pdf = stack.enter_context(pdfplumber.open(source))
        for number in pages:
            digital_page = digital_pdf.pages[number - 1]
            digital = extract_digital_tables(digital_page, path.parts[0])
            digital_page.close()
            docling, docling_html, unresolved = _docling_tables(
                document, number, table_items, ocr.get(number, []), render=images is not None
            )
            # Carry the complete heading path when the digital and Docling tables overlap.
            digital = [
                replace(
                    table,
                    heading_path=next(
                        (
                            other.heading_path
                            for other in docling
                            if other.bbox[1] < table.bbox[3] and table.bbox[1] < other.bbox[3]
                        ),
                        (),
                    ),
                )
                for table in digital
            ]
            review.digital_count += len(digital)
            review.docling_count += len(docling)
            label = f"{path.name} · page {number}"
            eta_table_two = path.name == "ETA 23-0859-v2-2026-04-14.pdf" and number == 34
            anchor = "eta-table-2" if eta_table_two else f"{artifact}-{number}"
            matrix = matrix_for(path, number)
            mismatch = tables_disagree(digital, docling)
            if mismatch:
                source_label = f"{path.as_posix()} p. {number}"
                if images is not None:
                    source_label = f"[{source_label}](#LINK#{anchor})"
                review.disagreements.append(
                    f"{source_label} · {len(digital)} pdfplumber tables / {len(docling)} Docling tables"
                )
            if unresolved:
                review.ocr_issues.append(
                    f"{path.as_posix()} p. {number} · table cells · "
                    + ", ".join(f"{code} ({count})" for code, count in sorted(unresolved.items()))
                )
            ready = [] if matrix or mismatch else digital or docling
            if ready and not digital:
                review.fallback_count += len(ready)
            candidates.append(
                {
                    "page": number,
                    "review_required": bool(matrix or mismatch),
                    "manual_csv": f"reports/phase2-hardboard/{matrix.slug}.csv" if matrix else None,
                    "selected": [asdict(table) for table in ready],
                    "pdfplumber": [asdict(table) for table in digital],
                    "docling": [asdict(table) for table in docling],
                }
            )
            if images is None or pdf is None:
                continue
            image = images / f"{artifact}-{number}.png"
            save_page_image(pdf, number, image)
            note = ""
            if matrix:
                note = f'<p>Manual review · <a href="phase2-hardboard/{matrix.slug}.csv">Complete the CSV</a>.</p>'
            elif mismatch:
                note = "<p>Review required. The extractors disagree on the row values.</p>"
            elif docling and not digital:
                note = "<p>Docling fallback.</p>"
            text = "\n".join(f"[{p.heading}] {p.text}" if p.heading else p.text for p in pieces if p.page == number)
            heading = f"ETA Annex 2 · Table 2 · PDF page {number}" if eta_table_two else label
            review.sections.append(
                f'<section id="{anchor}"><h2>{escape(heading)}</h2>{note}<div class="comparison"><div>'
                f'<h3>Original PDF page</h3><a href="{images.name}/{image.name}"><img '
                f'src="{images.name}/{image.name}" alt="{escape(label)}"></a></div><div>'
                + ("<h3>pdfplumber</h3>" + "".join(map(_html_rows, digital)) if digital else "")
                + "<h3>Docling</h3>"
                + ("".join(docling_html) or "<p>No table structure detected.</p>")
                + f"<details{' open' if not docling and not digital else ''}>"
                "<summary>Extracted text and heading paths</summary>"
                f"<pre>{escape(text)}</pre></details></div></div></section>"
            )
    output_path.write_text(
        json.dumps(
            {"path": path.as_posix(), "pages": candidates, "text_pieces": [asdict(piece) for piece in pieces]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return review
