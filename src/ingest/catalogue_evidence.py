"""Recover cited catalogue labels and rows from the printed digital layer."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import pdfplumber
from src.ingest.metadata import PlanMismatch
from src.ingest.pdf_tables import Bbox, TableRows

CATALOGUE = "SFS_Flachdach_Katalog_2025_DE_WEB.pdf"
_PAGES = (121, 139, 192)
_SLEEVE = re.compile(r"(FI-R-20[×xX]\d+n) (\d+) ([\d.]+) (\d{7})")
_SUBSTRATE_COLUMNS = (
    ("Stahlprofiltafeln", 286),
    ("Beton", 334),
    ("Holz", 374),
    ("Porenbeton", 414),
    ("Bimsbeton", 453),
    ("Kritische Untergründe", 502),
)


@dataclass(frozen=True)
class CatalogueEvidence:
    page: int
    kind: str
    heading: str
    text: str
    bbox: Bbox


def recover_substrate_index(path: Path, sha256: str) -> TableRows:
    """Read the printed page 12 matrix, using the page references to anchor each row."""
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise PlanMismatch("The source substrate index changed since approval.")
        stream.seek(0)
        with pdfplumber.open(stream, pages=[12]) as pdf:
            page = pdf.pages[0]
            words = page.extract_words()
    refs = sorted(
        (w for w in words if w["x0"] > 550 and 240 < w["top"] < 690 and w["text"].isdigit()),
        key=lambda w: w["top"],
    )
    rows = []
    boxes: list[Bbox] = []
    for ref in refs:
        code = [w for w in words if w["x0"] < 106 and abs(w["top"] - ref["top"]) < 5]
        marks = [w for w in words if w["text"] == "\uf06c" and abs(w["top"] - ref["top"]) < 9]
        occupied = [i for w in marks for i, (_, x) in enumerate(_SUBSTRATE_COLUMNS) if abs(w["x0"] - x) < 8]
        if len(code) != 1 or not marks or len(occupied) != len(marks) or len(set(occupied)) != len(marks):
            raise PlanMismatch("A printed substrate mark or product label could not be aligned with its row.")
        rows.append(
            [
                code[0]["text"],
                *("●" if i in occupied else "not marked" for i in range(len(_SUBSTRATE_COLUMNS))),
                ref["text"],
            ]
        )
        row_words = [*code, *marks, ref]
        boxes.append(
            (
                min(w["x0"] for w in row_words),
                min(w["top"] for w in row_words),
                max(w["x1"] for w in row_words),
                max(w["bottom"] for w in row_words),
            )
        )
    if len(rows) != 20 or not any(row[0] == "TI-6,3" and row[2] == "●" and row[-1] == "98" for row in rows):
        raise PlanMismatch("The substrate index differs from the reviewed catalogue p. 12.")
    box = (boxes[0][0], 222.0, max(box[2] for box in boxes), boxes[-1][3])
    labels = ["Bezeichnung", *(name for name, _ in _SUBSTRATE_COLUMNS), "Seite"]
    return TableRows(box, [labels, *rows], "pdfplumber", 1, ("Befestiger",), tuple(boxes))


def recover_plate_selection(page: pdfplumber.page.Page, selected: list[TableRows]) -> list[TableRows]:
    """Apply the two separately printed headers and recover the plate row on p. 203."""
    if len(selected) != 1 or not all(len(row) == 5 and row[2] == "not stated" for row in selected[0].rows):
        raise PlanMismatch("Unexpected geometry in the catalogue p. 203 fastener selection.")
    old = selected[0]
    fasteners = TableRows(
        old.bbox,
        [
            ["CL max. [mm]", "Bezeichnung", "VPE [St.]", "Art.-Nr."],
            *[[row[0], row[1], row[3], row[4]] for row in old.rows],
        ],
        "pdfplumber",
        1,
        (*old.heading_path, "Auswahl Befestiger"),
    )
    lines = page.extract_text_lines(return_chars=False)
    i = next(
        (
            i
            for i, line in enumerate(lines)
            if line["text"].startswith("IF/IG-C-82×40 ") and line["text"].endswith(" 100 1756723")
        ),
        -1,
    )
    if i < 1 or lines[i + 1]["text"] != "auf harten Untergründen":
        raise PlanMismatch("The reviewed plate description is absent from catalogue p. 203.")
    body = lines[i]["text"].removeprefix("IF/IG-C-82×40 ").removesuffix(" 100 1756723")
    box = (lines[i]["x0"], lines[i - 1]["top"], lines[i]["x1"], lines[i + 1]["bottom"])
    plate = TableRows(
        box,
        [
            ["Bezeichnung", "Anwendungshinweis", "VPE [St.]", "Art.-Nr."],
            ["IF/IG-C-82×40", body + " " + lines[i + 1]["text"], "100", "1756723"],
        ],
        "pdfplumber",
        1,
        (*old.heading_path, "Auswahl Lastverteilteller"),
        ((box[0], lines[i]["top"], box[2], box[3]),),
    )
    return [fasteners, plate]


def recover_catalogue(path: Path, sha256: str) -> list[CatalogueEvidence]:
    evidence = []
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise PlanMismatch(f"Catalogue fingerprint differs from the approved manifest: {path.name}")
        stream.seek(0)
        with pdfplumber.open(stream, pages=list(_PAGES)) as pdf:
            for page in pdf.pages:
                n = page.page_number
                lines = page.extract_text_lines(return_chars=False)
                for line in lines:
                    text: str = line["text"]
                    box: Bbox = (line["x0"], line["top"], line["x1"], line["bottom"])
                    if n == 121 and text.startswith("FI-Magnetset "):
                        evidence.append(CatalogueEvidence(n, "paragraph", "Werkzeuge und Zubehör", text, box))
                    elif n == 139 and (row := _SLEEVE.fullmatch(text)):
                        values = (
                            f"Bezeichnung: {row[1]} | Länge L [mm]: {row[2]} | VPE [St.]: {row[3]} | Art.-Nr.: {row[4]}"
                        )
                        evidence.append(CatalogueEvidence(n, "table_row", "FI-R-20n > Produktpalette", values, box))
                    elif n == 192 and text.startswith("Beton TI-T25-6,3 FI-P-16,0 FI-R-20n"):
                        evidence.append(CatalogueEvidence(n, "table_row", "Befestigungsuntergrund", text, box))
    counts = {n: sum(item.page == n for item in evidence) for n in _PAGES}
    if counts != {121: 1, 139: 13, 192: 1}:
        raise PlanMismatch(f"The catalogue evidence no longer matches the checked page layout: {counts}")
    return evidence
