"""Table corrections backed by the Phase 7 source-page review."""

from __future__ import annotations

import hashlib
import re
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pdfplumber
from src.ingest.metadata import PlanMismatch
from src.ingest.pdf_tables import TableRows
from src.ingest.pieces import Piece

OVERVIEW = "System and Product Overview_FR fastening systems_EN_V4.01.pdf"
_DOP = "BS-6,1_Declaration of Performance.pdf"
_FI = "FI-R-20n_Product Sheet_EN_V3.01.pdf"
_TIA = "TIA-T25-6.3_Product Sheet_EN_V3.01.pdf"
_BS = "BS-6.1_Product Sheet_EN_V3.01.pdf"
_FERMACELL = "2026_01_06 Hardboard pre-drilling recommendations_Fermacell_PowerPanel H2O_en.pdf"
_FERMACELL_NOTE = (
    "N/A: Not applicable due to possible incompatibilities between the cover board and the fastening system."
)
_LEGEND = {"1) For membrane and insulation securement", "2) For insulation securement", "3) For membrane securement"}
_OVERVIEW_HEADING = "Compatibility matrix"


def _overview(table: TableRows) -> TableRows:
    if len(table.rows) != 32 or any(len(row) != 26 for row in table.rows):
        raise PlanMismatch("The reviewed System and Product Overview matrix no longer matches its source.")
    levels = table.rows[:3]
    labels = ["Application/substrate", "Fastener material", "Fastener"]
    kind = type_ = ""
    for i in range(3, 26):
        system = "isofast" if i < 14 else "isotak" if i < 24 else "isoweld"
        if levels[0][i] != "not stated":
            type_ = levels[0][i]
        if levels[1][i] != "not stated":
            kind = levels[1][i]
        labels.append(f"{system} / {type_} / {kind} / {levels[2][i]}")
    rows = []
    substrate = material = ""
    for row in table.rows[3:]:
        if row[0] != "not stated":
            substrate = row[0]
            material = ""
        if row[1] != "not stated":
            material = row[1]
        if not substrate or not material or row[2] == "not stated" or set(row[3:]) - {"•", "not stated"}:
            raise PlanMismatch("The reviewed compatibility matrix has an unresolved row label or mark.")
        rows.append([substrate, material, *row[2:]])
    return replace(
        table, rows=[labels, *rows], header_rows=1, heading_path=("System and product overview", _OVERVIEW_HEADING)
    )


def overview_row(table: TableRows, row: list[str]) -> str | None:
    if not table.heading_path or table.heading_path[-1] != _OVERVIEW_HEADING:
        return None
    products = [
        re.sub(r" [123]\)$", "", column.rsplit(" / ", 1)[-1])
        for column, mark in zip(table.rows[0][3:], row[3:], strict=True)
        if mark == "•"
    ]
    return " · ".join(row[:3]) + " — recommended with: " + ", ".join(products)


def _conformity(table: TableRows) -> TableRows:
    rows = []
    for row in table.rows:
        if row and row[0].startswith("The performance of the product identified in points 1 is in conformity"):
            row = [cell if i == 0 or cell != row[0] else "not stated" for i, cell in enumerate(row)]
        rows.append(row)
    return replace(table, rows=rows)


def _sleeve(table: TableRows) -> TableRows:
    if len(table.rows) != 11 or any(len(row) != 3 or row[2] != "not stated" for row in table.rows):
        raise PlanMismatch("The reviewed FI-R-20n compatibility table lost its expected empty image column.")
    repairs = {
        "com- bined": "combined",
        "combi- ned": "combined",
        "solu- tion": "solution",
        "pre- assembled": "pre-assembled",
        "sub- strates": "substrates",
    }
    body = []
    for code, text, _ in table.rows:
        for before, after in repairs.items():
            text = text.replace(before, after)
        body.append([code, text])
    return replace(table, rows=[["Product code", "Description"], *body], header_rows=1)


def _tia(table: TableRows) -> list[TableRows]:
    if len(table.rows) != 22 or not table.rows[6][0].startswith("Combination table"):
        raise PlanMismatch("The TIA page 2 combination grid no longer matches the reviewed extraction.")
    columns = [0, 1, 2, 4, 5, 6, 7, 8, 9, 12]
    heading = ["Sleeve type", "Sleeve length [mm]"]
    for length in (70, 90, 120, 150):
        heading.extend(f"TIA-T25-6,3×{length} CL {bound} [mm]" for bound in ("min.", "max."))
    rows = []
    sleeve = ""
    for row in table.rows[8:]:
        if row[0] != "not stated":
            sleeve = row[0]
        if sleeve != "RP50n, RP75n":
            raise PlanMismatch("The merged sleeve label differs from the reviewed TIA grid.")
        rows.append([sleeve, *(row[i] for i in columns[1:])])
    return [
        replace(table, rows=table.rows[:6]),
        replace(table, rows=[heading, *rows], header_rows=1, heading_path=("TIA-T25-6,3", "Combination table")),
    ]


def _bs_accessories(table: TableRows) -> list[TableRows]:
    split = next(
        (
            i
            for i, row in enumerate(table.rows)
            if row[0] == "Recommendations for Installation Operating process Recommendation"
        ),
        None,
    )
    if split != 7 or len(table.rows) != 9 or any(len(row) != 3 or row[2] != "not stated" for row in table.rows):
        raise PlanMismatch("The BS-6,1 p. 5 grid no longer matches the printed accessories and installation tables.")
    x0, y0, x1, y1 = table.bbox
    return [
        replace(
            table,
            bbox=(x0, y0, x1, 623),
            rows=[["Product code", "Description"], *[row[:2] for row in table.rows[:split]]],
            header_rows=1,
        ),
        replace(
            table,
            bbox=(x0, 623, x1, y1),
            rows=[["Operating process", "Recommendation"], table.rows[-1][:2]],
            header_rows=1,
            heading_path=("Recommendations for Installation",),
        ),
    ]


def corrected_tables(path: PurePosixPath, page: int, selected: list[TableRows]) -> list[TableRows]:
    if path.name == _DOP and page == 3:
        return [_conformity(table) for table in selected]
    if (path.name, page) in {(OVERVIEW, 1), (_FI, 3), (_TIA, 2), (_BS, 5)}:
        if len(selected) != 1:
            raise PlanMismatch(f"Expected a single source grid before applying reviewed corrections: {path} p. {page}")
        if path.name == OVERVIEW:
            return [_overview(selected[0])]
        if path.name == _FI:
            return [_sleeve(selected[0])]
        if path.name == _BS:
            return _bs_accessories(selected[0])
        return _tia(selected[0])
    return selected


def corrected_text(root: Path, path: PurePosixPath, sha256: str, pieces: list[Piece]) -> list[Piece]:
    if path.name == _DOP:
        return [piece for piece in pieces if not (piece.page == 3 and piece.text.strip() == "K.BC")]
    if path.name == OVERVIEW:
        return [replace(piece, kind="footnote") if piece.text.strip() in _LEGEND else piece for piece in pieces]
    if path.name != _FERMACELL:
        return pieces
    pdf = (root / path).resolve(strict=True)
    if not pdf.is_relative_to(root) or pdf.relative_to(root).parts[0] != "Hardboard recommendations":
        raise PlanMismatch("The Fermacell footnote resolves outside the approved hardboard folder.")
    with pdf.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != sha256:
            raise PlanMismatch("The Fermacell source changed after the approved review.")
        source.seek(0)
        with pdfplumber.open(source, pages=[2]) as book:
            matches = book.pages[0].search(re.escape(_FERMACELL_NOTE), return_chars=False)
    if len(matches) != 1:
        raise PlanMismatch("Could not locate the reviewed Fermacell footnote on page 2.")
    match = matches[0]
    heading = "Fermacell Powerpanel H2O"
    box = match["x0"], match["top"], match["x1"], match["bottom"]
    number = max(piece.order_no for piece in pieces) + 1
    return [*pieces, Piece(2, "footnote", _FERMACELL_NOTE, heading, (heading,), box, number, "pdfplumber")]
