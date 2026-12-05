"""Apply printed column labels that the selected PDF reader did not flag."""

from __future__ import annotations

import re
from dataclasses import replace
from difflib import SequenceMatcher

from src.ingest.pdf_tables import TableRows

_BLANK = "not stated"
_CONTENTS = re.compile(r"^(.+?)\s*\.{5,}\s*(\d{1,3})$")
_ITEM = re.compile(r"^\d{1,2}[.)](?:\s|$)")
_FORM_HEADING = re.compile(
    r"(?:declared performance|erklärte leistung|performances? déclarées?|prestazion[ei] dichiarat[ae])",
    re.I,
)
_FEATURE = re.compile(
    r"essential characteristics?|wesentliche merkmale|"
    r"caract[ée]ristiques(?: essentielles)?|caratteristiche(?: essenziali)?",
    re.I,
)
_RESULT = re.compile(r"performance[s]?|leistung(?:en)?|prestazion[ei]", re.I)
_FOOTER = re.compile(
    r"^(?:the performance of the product identified|die leistung des produkts|"
    r"(?:les performances|la performance) du produit|la prestazione del prodotto)",
    re.I,
)
_LABEL = re.compile(
    r"(?:product (?:code|name)|description|designation|bezeichnung|beschreibung|"
    r"codice prodotto|descrizione|désignation|article no\.?|art\.-nr\.|mat(?:erial)?\.? no\.?|"
    r"vpe|pu|q\.tà|nr\. materiale|seite|page|cond\.|length|diameter|thickness|"
    r"länge|durchmesser|épaisseur|longueur|longhezza|diametro|operating process|recommendation|"
    r"test method|requirement[s]?|value|result[s]?|performance|substrate|unit|"
    r"fastener|sleeve|stress plate|(?:cl|l|tl|sd)[. ]*(?:min\.?|max\.?)?)(?:\s*\[[^\]]+\])?",
    re.I,
)


def _form(table: TableRows, rows: list[list[str]]) -> list[TableRows]:
    if not rows:
        return []
    width = max(map(len, rows))
    if width == 1:
        contents = [match.groups() for row in rows if (match := _CONTENTS.fullmatch(row[0]))]
        if len(contents) == len(rows):
            return [replace(table, rows=[["Section", "Page"], *[list(entry) for entry in contents]], header_rows=1)]
    if width in (2, 3) and any(_ITEM.match(row[0]) for row in rows):
        labels = ["Declaration field", "Declared value"]
        if width == 3:
            labels.insert(0, "Declaration item")
        return [replace(table, rows=[labels, *rows], header_rows=1)]
    return [replace(table, rows=rows, header_rows=0)]


def _declaration(table: TableRows) -> list[TableRows]:
    for i, row in enumerate(table.rows[:-1]):
        if not any(_FEATURE.fullmatch(cell) for cell in row) or not any(_RESULT.fullmatch(cell) for cell in row):
            continue
        prefix = table.rows[:i]
        labels = list(row)
        heading = table.heading_path
        headers = [labels]
        if prefix:
            title = next((m[0] for cell in prefix[-1] if (m := _FORM_HEADING.fullmatch(cell))), None)
            if title:
                heading = (*heading, title)
                headers.insert(0, [title if cell != _BLANK else _BLANK for cell in labels])
                prefix = prefix[:-1]
        if len(labels) == 3 and labels[0] == _BLANK:
            labels[0] = "Declaration item"
        end = next(
            (
                j
                for j, following in enumerate(table.rows[i + 1 :], i + 1)
                if _ITEM.match(following[0]) or any(_FOOTER.match(cell) for cell in following)
            ),
            len(table.rows),
        )
        return [
            *_form(table, prefix),
            replace(table, rows=[*headers, *table.rows[i + 1 : end]], header_rows=len(headers), heading_path=heading),
            *_form(table, table.rows[end:]),
        ]
    return _form(table, table.rows)


def _overlaps(a: TableRows, b: TableRows) -> bool:
    return all(
        min(a.bbox[i + 2], b.bbox[i + 2]) - max(a.bbox[i], b.bbox[i])
        >= 0.65 * min(a.bbox[i + 2] - a.bbox[i], b.bbox[i + 2] - b.bbox[i])
        for i in (0, 1)
    )


def _column(rows: list[list[str]], col: int) -> list[str]:
    return [" ".join(row[col].casefold().split()) for row in rows if col < len(row) and row[col] != _BLANK]


def _borrowed_headers(table: TableRows, other: TableRows) -> TableRows | None:
    """Read the other reader's printed labels when ordered body values align."""
    width = max(map(len, table.rows))
    headers = other.rows[: other.header_rows]
    reference = [_column(other.rows[other.header_rows :], col) for col in range(max(map(len, headers)))]
    matching: dict[int, int] = {}
    for col in range(width):
        values = _column(table.rows, col)
        if len(values) < 3 or len(set(values)) < 2:
            continue
        scores = []
        for peer, observed in enumerate(reference):
            seq = SequenceMatcher(None, values, observed, autojunk=False)
            common = sum(block.size for block in seq.get_matching_blocks())
            if common >= 3:
                scores.append((common / len(values), peer))
        scores.sort(reverse=True)
        if scores and scores[0][0] >= 0.8 and (len(scores) == 1 or scores[0][0] - scores[1][0] >= 0.15):
            matching[col] = scores[0][1]
    indexes = list(matching.values())
    if len(indexes) < min(2, width) or sorted(set(indexes)) != indexes:
        return None
    projected = [
        [row[matching[col]] if col in matching and matching[col] < len(row) else _BLANK for col in range(width)]
        for row in headers
    ]
    if not any(cell != _BLANK for row in projected for cell in row):
        return None
    return replace(
        table,
        rows=[*projected, *table.rows],
        header_rows=len(projected),
        heading_path=table.heading_path or other.heading_path,
    )


def with_table_headers(
    table: TableRows, *, declaration: bool = False, peers: tuple[TableRows, ...] = ()
) -> list[TableRows]:
    if table.header_rows or len(table.rows) < 2:
        return [table]
    if declaration:
        return _declaration(table)
    first = [cell for cell in table.rows[0] if cell != _BLANK]
    if len(first) >= 2 and sum(bool(_LABEL.fullmatch(cell)) for cell in first) >= max(2, len(first) - 1):
        return [replace(table, header_rows=1)]
    candidates = [
        labelled
        for peer in peers
        if peer.header_rows and _overlaps(table, peer) and (labelled := _borrowed_headers(table, peer)) is not None
    ]
    if len(candidates) == 1:
        return candidates
    return [table]
