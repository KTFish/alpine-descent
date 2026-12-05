"""Read the non-PDF formats selected by the SFS manifest."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from docx import Document
from docx.oxml.ns import qn
from openpyxl import load_workbook  # type: ignore[import-untyped]
from openpyxl.cell import Cell  # type: ignore[import-untyped]
from openpyxl.utils import get_column_letter, range_boundaries  # type: ignore[import-untyped]
from openpyxl.worksheet.worksheet import Worksheet  # type: ignore[import-untyped]
from src.ingest.metadata import PlanMismatch


@dataclass(frozen=True)
class NonPdfPiece:
    text: str
    location: str
    kind: str
    heading: str | None = None
    product_codes: tuple[str, ...] = ()


_WORD_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
_WORD_BLOCKS = {qn("w:p"), qn("w:tbl")}
_WORD_BREAKS = {qn("w:br"): "\n", qn("w:cr"): "\n", qn("w:tab"): "\t"}


def _word_blocks(element: ET.Element) -> Iterator[ET.Element]:
    for child in element:
        if child.tag in _WORD_BLOCKS:
            yield child
        elif child.tag == qn("w:sdt"):
            content = child.find("w:sdtContent", _WORD_NS)
            if content is not None:
                yield from _word_blocks(content)


def _word_paragraph(element: ET.Element) -> str:
    # Read visible run text in XML order, including runs inside content controls.
    return "".join(
        (node.text or "") if node.tag == qn("w:t") else _WORD_BREAKS.get(node.tag, "")
        for run in element.iter(qn("w:r"))
        for node in run
    ).strip()


def _word_rows(table: ET.Element) -> Iterator[tuple[int, str]]:
    for number, row in enumerate(table.findall("w:tr", _WORD_NS), 1):
        fields: list[str] = []
        for cell in row.findall("w:tc", _WORD_NS):
            values: list[str] = []
            for block in _word_blocks(cell):
                if block.tag == qn("w:p"):
                    values.append(_word_paragraph(block))
                else:
                    values.extend(text for _, text in _word_rows(block))
            fields.append("\n".join(filter(None, values)))
        if any(fields):
            yield number, " | ".join(fields)


def _word_piece(block: ET.Element, location: str) -> Iterator[NonPdfPiece]:
    if block.tag == qn("w:p"):
        if text := _word_paragraph(block):
            yield NonPdfPiece(text, location, "paragraph")
    else:
        for row, text in _word_rows(block):
            yield NonPdfPiece(text, f"{location};row={row}", "table_row")


def read_docx(path: Path) -> Iterator[NonPdfPiece]:
    with path.open("rb") as stream:
        document = Document(stream)
    blocks = enumerate(_word_blocks(ET.fromstring(document.element.body.xml)), 1)
    for number, section in enumerate(document.sections, 1):
        for variant, header in (
            ("first", section.first_page_header),
            ("default", section.header),
            ("even", section.even_page_header),
        ):
            if not header.is_linked_to_previous:
                for index, block in enumerate(_word_blocks(ET.fromstring(header._element.xml)), 1):
                    yield from _word_piece(block, f"section={number};header={variant};block={index}")
        for index, block in blocks:
            yield from _word_piece(block, f"section={number};body;block={index}")
            if block.find("w:pPr/w:sectPr", _WORD_NS) is not None:
                break
        for variant, footer in (
            ("first", section.first_page_footer),
            ("default", section.footer),
            ("even", section.even_page_footer),
        ):
            if not footer.is_linked_to_previous:
                for index, block in enumerate(_word_blocks(ET.fromstring(footer._element.xml)), 1):
                    yield from _word_piece(block, f"section={number};footer={variant};block={index}")


_ISSUE_LABEL = re.compile(r"(?:^|\n|\|)\s*(?:FR[ -]INFO\b.*?\bIssue No\.|(?:Issue )?Date\s*:|Issued on\b)", re.I)
_FULL_DATE = re.compile(
    r"(?<!\d)(?:\d{4}[-._]\d{2}[-._]\d{2}|\d{1,2}\.\d{1,2}\.\d{4}"
    r"|\d{1,2}[.]?\s+[A-Za-z]+\s+\d{4})(?!\d)"
)


def docx_issue_dates(text: str) -> set[str]:
    """Return explicit dates from lines labelled as document dates."""
    dates: set[str] = set()
    for match in _ISSUE_LABEL.finditer(text):
        line = text[match.end() :].partition("\n")[0].partition("|")[0]
        for value in _FULL_DATE.findall(line):
            normalized = value.replace("_", "-")
            formats = ("%Y-%m-%d", "%Y.%m.%d", "%d.%m.%Y", "%d %B %Y", "%d %b %Y")
            if " " in normalized:
                normalized = " ".join(normalized.replace(".", "").split())
            for fmt in formats:
                try:
                    dates.add(datetime.strptime(normalized, fmt).date().isoformat())
                except ValueError:
                    continue
                break
    return dates


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime | date):
        return value.isoformat()
    return " ".join(str(value).split())


def _column_names(sheet: Worksheet) -> dict[int, str]:
    first: tuple[Cell, ...] = next(sheet.iter_rows(max_row=1), ())
    labels = {
        i: text
        for i, cell in enumerate(first, 1)
        if isinstance(cell.value, str)
        and (text := _cell_text(cell.value))
        and len(text) <= 80
        and any(char.isalpha() for char in text)
    }
    ranges = [table.ref for table in sheet.tables.values() if table.headerRowCount]
    if sheet.auto_filter.ref:
        ranges.append(sheet.auto_filter.ref)
    if ranges:
        columns: set[int] = set()
        for ref in ranges:
            left, top, right, _ = range_boundaries(ref)
            if top == 1:
                columns.update(range(left, right + 1))
        return {i: text for i, text in labels.items() if i in columns}
    if len(labels) < 2 or len(labels) != sum(bool(_cell_text(cell.value)) for cell in first):
        return {}
    # Without a declared header, require both formatting and a change in the data type below it.
    if not all(first[i - 1].font.bold for i in labels):
        return {}
    if any(
        cell.value is not None and not isinstance(cell.value, str) and not cell.font.bold
        for row in sheet.iter_rows(min_row=2, max_row=min(sheet.max_row, 6))
        for i, cell in enumerate(row, 1)
        if i in labels
    ):
        return labels
    return {}


UNCACHED_FORMULA = "not stated (formula has no cached value)"


def read_xlsx(path: Path) -> Iterator[NonPdfPiece]:
    with (
        closing(load_workbook(path, data_only=False)) as source,
        closing(load_workbook(path, data_only=True)) as cached,
    ):
        for sheet in source.worksheets:
            labels = _column_names(sheet)
            counts = Counter(labels.values())
            for number, row in enumerate(sheet.iter_rows(), 1):
                fields = []
                for i, cell in enumerate(row, 1):
                    value = cell.value
                    if cell.data_type == "f":
                        value = cached[sheet.title].cell(row=number, column=i).value
                        if value is None:
                            value = UNCACHED_FORMULA
                    if not (text := _cell_text(value)):
                        continue
                    column = get_column_letter(i)
                    label = labels.get(i) if number > 1 else None
                    if label and counts[label] > 1:
                        label = f"{label} ({column})"
                    fields.append(f"{label or column}: {text}")
                if fields:
                    yield NonPdfPiece(" | ".join(fields), f"sheet={sheet.title};row={number}", "sheet_row", sheet.title)


NO_NARRATION = "1\n00:00:00,000 --> 00:00:01,000\n[No spoken narration in this video.]"
_TIME = r"\d{2,}:[0-5]\d:[0-5]\d,\d{3}"
_TIME_RANGE = re.compile(rf"({_TIME})[ \t]+-->[ \t]+({_TIME})(?:[ \t]+.*)?")
_MIN_PASSAGE = 45_000
_TARGET_PASSAGE = 65_000
_MAX_PASSAGE = 90_000


@dataclass(frozen=True)
class Cue:
    start: int
    end: int
    text: str


def _milliseconds(value: str) -> int:
    hours, minutes, seconds, fraction = map(int, re.split("[:,]", value))
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + fraction


def _timestamp(value: int) -> str:
    seconds, fraction = divmod(value, 1000)
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours:02}:{minute:02}:{second:02}.{fraction:03}"


def parse_srt(text: str) -> list[Cue]:
    cues: list[Cue] = []
    for number, block in enumerate(re.split(r"\n[ \t]*\n", text.strip()), 1):
        if not block.strip():
            continue
        lines = block.splitlines()
        match = _TIME_RANGE.fullmatch(lines[1].strip()) if len(lines) >= 2 else None
        if not lines[0].strip().isdecimal() or not match:
            raise ValueError(f"Invalid SRT cue at block {number}")
        start, end = map(_milliseconds, match.groups())
        if end < start or (cues and start < cues[-1].start):
            raise ValueError(f"Invalid SRT timing order at block {number}")
        if spoken := " ".join(" ".join(lines[2:]).split()):
            cues.append(Cue(start, end, spoken))
    return cues


def _span(cues: list[Cue]) -> int:
    return max(cue.end for cue in cues) - cues[0].start


def srt_passages(cues: list[Cue]) -> list[list[Cue]]:
    passages: list[list[Cue]] = []
    start = 0
    end = 0
    for i, cue in enumerate(cues):
        if i > start and (end - cues[start].start >= _TARGET_PASSAGE or cue.end - cues[start].start > _MAX_PASSAGE):
            passages.append(cues[start:i])
            start = i
            end = cue.end
        else:
            end = max(end, cue.end)
    if start < len(cues):
        passages.append(cues[start:])
    if len(passages) >= 2 and _span(passages[-1]) < _MIN_PASSAGE:
        tail = passages[-2] + passages[-1]
        if _span(tail) <= _MAX_PASSAGE:
            passages[-2:] = [tail]
        else:
            for split in range(len(passages[-2]) - 1, 0, -1):
                left, right = tail[:split], tail[split:]
                if all(_MIN_PASSAGE <= _span(part) <= _MAX_PASSAGE for part in (left, right)):
                    passages[-2:] = [left, right]
                    break
    return passages


def read_srt(path: Path) -> list[NonPdfPiece] | None:
    text = path.read_text(encoding="utf-8-sig")
    if text.rstrip("\n") == NO_NARRATION:
        return None
    return [
        NonPdfPiece(" ".join(cue.text for cue in passage), _timestamp(passage[0].start), "transcript")
        for passage in srt_passages(parse_srt(text))
    ]


_IMAGE_TYPES = {"AI": "Application image", "PSI": "PSI image"}
_SUBSTRATES = ("Aerated concrete", "Critial deck", "Critical deck", "Aerated", "Concrete", "Steel", "Timber")
_APPLICATIONS = {"Thick insu", "Thin insu"}
_IMAGE_PRODUCT = re.compile(r"(?=.*\d)[A-Z][A-Z0-9.,×x()\-]*")


def read_image_name(path: PurePosixPath) -> Iterator[NonPdfPiece]:
    stem = re.sub(r"_(?:high|low)\Z", "", path.stem)
    prefix, _, details = stem.partition("_")
    for substrate in _SUBSTRATES:
        if details.startswith((substrate + "_", substrate + " ")):
            break
    else:
        raise PlanMismatch(f"FR Images filename has no recognized substrate: {path}")
    tokens = details[len(substrate) + 1 :].split("_")
    applications = [token for token in tokens if token in _APPLICATIONS]
    products = [token for token in tokens if token not in _APPLICATIONS]
    if (
        prefix not in _IMAGE_TYPES
        or not products
        or any(not (_IMAGE_PRODUCT.fullmatch(token) or token in {"IF", "IRC"}) for token in products)
    ):
        raise PlanMismatch(f"FR Images filename has an unrecognized type or product identifier: {path}")
    fields = [f"{_IMAGE_TYPES[prefix]}.", f"Substrate: {substrate}."]
    if applications:
        fields.append(f"Application: {', '.join(applications)}.")
    fields.append(f"Products: {', '.join(products)}.")
    codes = tuple(dict.fromkeys(re.sub(r"(?<=\d)\.(?=\d)", ",", token) for token in products))
    yield NonPdfPiece(" ".join(fields), "filename", "image", product_codes=codes)
