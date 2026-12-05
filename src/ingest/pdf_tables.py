"""Extract digital SFS tables and preserve disagreements for review."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pdfplumber.page import Page
    from pdfplumber.table import Table

Bbox = tuple[float, float, float, float]


@dataclass(frozen=True)
class TableRows:
    bbox: Bbox
    rows: list[list[str]]
    read_by: str
    header_rows: int = 0
    heading_path: tuple[str, ...] = ()
    row_bboxes: tuple[Bbox, ...] = ()


def catalogue_marks(value: str) -> str:
    return value.replace("\uf06c", "●")


def _cell_text(value: str | None) -> str:
    return " ".join((value or "").split()) or "not stated"


def fill_product_spans(rows: list[list[str | None]]) -> list[list[str]]:
    """Carry a merged value down and reset it at each real cell, including blanks."""
    if not rows:
        return []
    above = ["not stated"] * len(rows[0])
    filled = []
    for row in rows:
        above = [old if value is None else _cell_text(value) for old, value in zip(above, row, strict=True)]
        filled.append(above)
    return filled


def _product_rows(page: Page, table: Table) -> TableRows:
    raw = table.extract()
    header_index = next(
        (i for i, row in enumerate(raw[:-1]) if re.search(r"\bproduct\s+code\b", " ".join(map(_cell_text, row)), re.I)),
        None,
    )
    if header_index is None:
        return TableRows(table.bbox, [[_cell_text(cell) for cell in row] for row in raw], "pdfplumber")

    # A ruled header can itself be a single merged cell. Place its actual words
    # over the column intervals established by the first body row.
    header = table.rows[header_index]
    body = raw[header_index + 1 :]
    first_cells = table.rows[header_index + 1].cells
    words = page.crop(header.bbox).extract_words()
    label_top = next(
        (
            word["top"]
            for word, after in zip(words, words[1:], strict=False)
            if word["text"].casefold() == "product" and after["text"].casefold() == "code"
        ),
        None,
    )
    if label_top is None or any(cell is None for cell in first_cells):
        return TableRows(table.bbox, [[_cell_text(cell) for cell in row] for row in raw], "pdfplumber")
    labels = []
    for cell in first_cells:
        assert cell is not None
        left, _, right, _ = cell
        labels.append(
            " ".join(
                word["text"]
                for word in words
                if word["top"] >= label_top - 1 and left <= (word["x0"] + word["x1"]) / 2 < right
            )
        )
    # Lines can delineate an unlabelled spacer. Empty cells under a real column
    # heading are retained, even when empty in every row.
    columns = [i for i, label in enumerate(labels) if label or any(row[i] for row in body)]
    return TableRows(
        (table.bbox[0], label_top, table.bbox[2], table.bbox[3]),
        [
            [labels[i] or "not stated" for i in columns],
            *[[row[i] for i in columns] for row in fill_product_spans(body)],
        ],
        "pdfplumber",
        1,
    )


def split_catalogue_row(row: list[str | None]) -> list[str] | None:
    """Split the printed CL and sleeve code while preserving every other column."""
    if not row or not (match := re.fullmatch(r"(\d+)\s+(\S.*)", _cell_text(row[0]))):
        return None
    return [match[1], match[2], *map(_cell_text, row[1:])]


def _catalogue_selection(table: Table) -> TableRows | None:
    raw = table.extract()
    headers = " ".join(_cell_text(cell) for row in raw for cell in row)
    if not re.search(r"\bCL\s*\[mm\]", headers, re.I):
        return None
    rows = [split for row in raw if (split := split_catalogue_row(row)) is not None]
    if not rows:
        return None
    if all(len(row) == 7 for row in rows) and "Tülle" in headers and "Befestiger" in headers:
        labels = [
            "CL [mm]",
            "Sleeve code",
            "Sleeve VPE [St.]",
            "Sleeve Art.-Nr.",
            "Fastener code",
            "Fastener VPE [St.]",
            "Fastener Art.-Nr.",
        ]
        return TableRows(table.bbox, [labels, *rows], "pdfplumber", 1)
    return TableRows(table.bbox, rows, "pdfplumber")


def extract_digital_tables(page: Page, folder: str) -> list[TableRows]:
    if len(page.chars) < 50:
        return []
    if folder == "Product Sheets" and page.horizontal_edges:
        left = min(edge["x0"] for edge in page.horizontal_edges)
        right = max(edge["x1"] for edge in page.horizontal_edges)
        if left < right:
            table = page.find_table(
                {"vertical_strategy": "lines", "horizontal_strategy": "lines", "explicit_vertical_lines": [left, right]}
            )
            return [_product_rows(page, table)] if table is not None else []
    if folder == "Catalogues":
        selections = [
            selection
            for table in page.find_tables({"vertical_strategy": "text", "horizontal_strategy": "lines"})
            if (selection := _catalogue_selection(table)) is not None
        ]
        if selections:
            return selections
    return [
        TableRows(table.bbox, [[_cell_text(cell) for cell in row] for row in table.extract()], "pdfplumber")
        for table in page.find_tables({"vertical_strategy": "lines", "horizontal_strategy": "lines"})
    ]


def _row_values(tables: list[TableRows]) -> list[list[tuple[str, ...]]]:
    return [
        [
            tuple(_cell_text(cell) for cell in row)
            for row in table.rows[table.header_rows :]
            if any(_cell_text(cell) != "not stated" for cell in row)
        ]
        for table in sorted(tables, key=lambda table: (table.bbox[1], table.bbox[0]))
    ]


def tables_disagree(digital: list[TableRows], docling: list[TableRows]) -> bool:
    return bool(digital and docling and _row_values(digital) != _row_values(docling))
