"""Preserve Docling heading paths and normalize source-backed OCR list markers."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.text import SectionHeaderItem, TextItem
from pydantic import BaseModel

if TYPE_CHECKING:
    from docling_core.types.doc.document import DoclingDocument

from src.ingest.pdf_tables import Bbox

_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U000323af]")


class OcrCell(BaseModel):
    text: str
    bbox: Bbox


@dataclass(frozen=True)
class Piece:
    page: int
    kind: str
    text: str
    heading: str
    heading_path: tuple[str, ...]
    bbox: Bbox
    order_no: int
    read_by: str


def _word_borders(text: str) -> tuple[int, int]:
    marker = re.match(r"\s*(?:[•●▪◦]\s*)?", text)
    assert marker is not None
    return marker.end(), len(text.rstrip()) - 1


def clean_ocr_text(text: str, *, list_item: bool, ocr_characters: set[str]) -> tuple[str, int, list[str]]:
    """Replace isolated boundary markers, leaving and reporting other OCR glyphs."""
    result = list(text)
    replacements = 0
    report = []
    start, end = _word_borders(text)
    for match in _CJK.finditer(text):
        pos = match.start()
        char = match[0]
        if char not in ocr_characters:
            continue
        adjacent = (pos > 0 and _CJK.fullmatch(text[pos - 1])) or _CJK.match(text, pos + 1)
        if list_item and pos in {start, end} and not adjacent:
            result[pos] = "*"
            replacements += 1
        else:
            report.append(f"U+{ord(char):04X}")
    return "".join(result), replacements, report


def ocr_cells_in_box(cells: list[OcrCell], box: Bbox) -> list[OcrCell]:
    left, top, right, bottom = box
    return [
        cell
        for cell in cells
        if cell.bbox[0] < right and cell.bbox[2] > left and cell.bbox[1] < bottom and cell.bbox[3] > top
    ]


def items_with_headings(
    document: DoclingDocument, path: PurePosixPath
) -> Iterator[tuple[TextItem | TableItem, tuple[str, ...]]]:
    headings: list[tuple[int, str]] = []
    # This reviewed FR Info repeats subsection names beneath explicit Old/New parents.
    # Preserve those source headings if the inferred PDF outline ranks them equally.
    reviewed_fr_info = path.parts[0] == "FR Infos" and path.name.startswith("FR_Info 2024-003_")
    for item, _ in document.iterate_items(traverse_pictures=True):
        if isinstance(item, SectionHeaderItem):
            title = " ".join(item.text.split())
            level = item.level
            if reviewed_fr_info:
                if title in {"Old definition (SFS)", "New definition (SFS and Guardian)"}:
                    level = 1
                elif title in {"Seam fastening", "Field fastening (isoweld)"} or title.startswith("SFS recommendation"):
                    level = 2
            while headings and headings[-1][0] >= level:
                headings.pop()
            if title:
                headings.append((level, title))
        elif isinstance(item, TextItem) and item.label.value == "title":
            headings.clear()
        if isinstance(item, (TextItem, TableItem)):
            yield item, tuple(title for _, title in headings)


def extract_text_pieces(
    document: DoclingDocument,
    path: PurePosixPath,
    ocr: dict[int, list[OcrCell]],
) -> tuple[list[Piece], int, list[str]]:
    pieces: list[Piece] = []
    replacements = 0
    issues = []
    for item, heading in items_with_headings(document, path):
        if not isinstance(item, TextItem) or not item.prov:
            continue
        provenance = [
            (p, p.bbox.to_top_left_origin(document.pages[p.page_no].size.height).as_tuple()) for p in item.prov
        ]
        item_ocr = [cell for p, box in provenance for cell in ocr_cells_in_box(ocr.get(p.page_no, []), box)]
        cjk = {match[0] for cell in item_ocr for match in _CJK.finditer(cell.text)}
        value, count, unresolved = clean_ocr_text(
            item.text, list_item=item.label.value == "list_item", ocr_characters=cjk
        )
        replacements += count
        if unresolved:
            pages = ", ".join(str(p) for p in sorted({p.page_no for p, _ in provenance}))
            issues.append(f"{path.as_posix()} p. {pages} · {item.self_ref} · {', '.join(unresolved)}")
        for p, box in provenance:
            text = value[p.charspan[0] : p.charspan[1]] if len(provenance) > 1 else value
            if text.strip():
                pieces.append(
                    Piece(
                        p.page_no,
                        item.label.value,
                        text,
                        " > ".join(heading),
                        heading,
                        box,
                        len(pieces) + 1,
                        "docling_ocr" if ocr_cells_in_box(ocr.get(p.page_no, []), box) else "docling",
                    )
                )
    return pieces, replacements, issues
