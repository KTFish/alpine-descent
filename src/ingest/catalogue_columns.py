"""Recover catalogue columns from their printed position on the approved PDF."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING

from src.ingest.pdf_tables import Bbox, TableRows

if TYPE_CHECKING:
    from pdfplumber.page import Page

_SECTIONS = {
    "kombinierbare produkte",
    "werkzeuge und zubehör",
    "utensili e accessori",
    "utensili ed accessori",
    "prodotti combinabili",
    "produits compatibles",
    "outils et accessoires",
}
_LABELS = {
    "Bezeichnung Beschreibung": ("Bezeichnung", "Beschreibung"),
    "Codice prodotto Descrizione": ("Codice prodotto", "Descrizione"),
    "Désignation Description": ("Désignation", "Description"),
    "Désignation Description Code": ("Désignation", "Description", "Code"),
    "Product Code Description Code": ("Product Code", "Description", "Code"),
}
_CODE_LABELS = {labels[0] for labels in _LABELS.values()}
_BLANK = "not stated"


def is_link_section(heading: str | None) -> bool:
    return bool(heading and heading.rsplit(" > ", 1)[-1].casefold().strip() in _SECTIONS)


def row_codes(text: str) -> set[str]:
    result = set()
    for field in text.split(" | "):
        label, separator, value = field.partition(": ")
        if separator and label in _CODE_LABELS and value != _BLANK:
            result.update(value.split("; "))
    return result


def table_codes(text: str) -> set[str]:
    lines = text.splitlines()
    if not lines:
        return set()
    column = next((i for i, value in enumerate(lines[0].split(" | ")) if value in _CODE_LABELS), None)
    if column is None:
        return set()
    return {
        code
        for line in lines[1:]
        for fields in [line.split(" | ")]
        if len(fields) > column
        for code in fields[column].split("; ")
        if code and code != _BLANK
    }


def _field(page: Page, box: Bbox) -> str:
    return (
        "; ".join(" ".join(line.split()) for line in (page.crop(box).extract_text() or "").splitlines() if line.strip())
        or _BLANK
    )


def _french_embedded_header(page: Page, table: TableRows) -> TableRows | None:
    """The ruled grid on FR p. 67 includes the title and a duplicate first row."""
    lines = page.extract_text_lines(return_chars=False)
    header = next((line for line in lines if line["text"] == "Désignation Description Code"), None)
    if header is None:
        return None
    labels = _LABELS[header["text"]]
    header_box = (header["x0"] - 1, header["top"] - 1, header["x1"] + 1, header["bottom"] + 1)
    words = {word["text"]: word for word in page.crop(header_box).extract_words()}
    left = header_box[0]
    description = words["Description"]["x0"] - 3
    article = words["Code"]["x1"] - 36
    rows, boxes = [], []
    for line in lines:
        if not header["bottom"] < line["top"] < table.bbox[3] or line["x0"] > left + 4:
            continue
        y0, y1 = line["top"] - 1, line["bottom"] + 1
        fields = [
            _field(page, (start, y0, end, y1))
            for start, end in ((left, description), (description, article), (article, page.bbox[2]))
        ]
        if fields[0] != _BLANK and fields[-1].isdigit():
            rows.append(fields)
            boxes.append((left, y0, page.bbox[2], y1))
    if len(rows) != 3:
        return None
    return replace(
        table,
        rows=[list(labels), *rows],
        header_rows=1,
        row_bboxes=tuple(boxes),
        bbox=(left, header["top"], page.bbox[2], boxes[-1][3]),
    )


def linked_columns(page: Page, table: TableRows, *, german_continuation: bool = False) -> TableRows | None:
    """Read the code to the left of each ruled description row."""
    if not is_link_section(" > ".join(table.heading_path)):
        return None
    if page.page_number == 67 and table.heading_path[-1].casefold() == "outils et accessoires":
        return _french_embedded_header(page, table)
    nearby = [
        line
        for line in page.extract_text_lines(return_chars=False)
        if line["text"] in _LABELS and 0 <= table.bbox[1] - line["top"] <= 24
    ]
    if nearby:
        header = max(nearby, key=lambda line: line["top"])
        labels = _LABELS[header["text"]]
        header_words = page.crop(
            (header["x0"] - 2, header["top"] - 0.5, header["x1"] + 2, header["bottom"] + 1)
        ).extract_words()
        descriptions = [word for word in header_words if word["text"] == labels[1]]
        if len(descriptions) != 1:
            return None
        left, right, top = header["x0"] - 2, descriptions[0]["x0"] - 4, header["top"]
    elif german_continuation:
        # Page 97 continues the accessories table whose labels are printed on the facing page.
        labels = ("Bezeichnung", "Beschreibung")
        left, right, top = 26.0, table.bbox[0] - 1, table.bbox[1]
    else:
        return None
    if right - left < 40:
        return None
    grids = [
        grid for grid in page.find_tables() if all(abs(a - b) <= 2 for a, b in zip(grid.bbox, table.bbox, strict=True))
    ]
    if len(grids) != 1:
        return None
    grid = grids[0]
    extracted = grid.extract()
    mixed_reference = labels == ("Désignation", "Description") and page.page_number == 73
    if mixed_reference:
        labels = (*labels, "Renvoi", "Code")
    if len(extracted) != len(table.rows) - table.header_rows or any(not row for row in extracted):
        return None
    rows = []
    boxes: list[Bbox] = []
    for grid_row, values in zip(grid.rows, extracted, strict=True):
        y0, y1 = grid_row.bbox[1], grid_row.bbox[3]
        cell = page.crop((left, y0, right, y1)).extract_text() or ""
        codes: list[str] = []
        for line in cell.splitlines():
            val = " ".join(line.split())
            if not val:
                continue
            if codes and codes[-1].endswith("-") and re.fullmatch(r"[A-Z]{3,}", val):
                codes[-1] = codes[-1][:-1] + val
            else:
                codes.append(val)
        if not codes or any(not re.search(r"[A-Za-z]", code) for code in codes):
            return None
        row = ["; ".join(codes), " ".join((values[0] or "").split()) or _BLANK]
        xmax = grid_row.bbox[2]
        if mixed_reference:
            row.append(" ".join((values[1] or "").split()) or _BLANK)
        if len(labels) >= 3:
            row.append(_field(page, (grid.bbox[2] - 1, y0, page.bbox[2], y1)))
            xmax = page.bbox[2]
        elif len(values) != 1:
            return None
        rows.append(row)
        boxes.append((left, y0, xmax, y1))
    return replace(
        table,
        bbox=(left, top, max(box[2] for box in boxes), table.bbox[3]),
        rows=[list(labels), *rows],
        header_rows=1,
        row_bboxes=tuple(boxes),
    )
