"""Recover replacement-character spans from the source PDF's text layer."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import pdfplumber
from pypdf import PdfReader
from src.ingest.manifest import normalize_space
from src.ingest.metadata import PlanMismatch
from src.ingest.pieces import Piece

if TYPE_CHECKING:
    from pdfplumber.page import Page


_CID = r"(?:\(cid:1\)|\x01)"
_SYMBOL = rf"(?:{_CID}|[^\w\s\ufffd])"


def _source_span(text: str, page: Page, item: Piece) -> str | None:
    # Keep whitespace on both sides of the placeholder when the node text has it.
    pattern = re.compile(
        r"(?<!\w)"
        + (r"\s*" + _SYMBOL + r"\s*").join(r"\s+".join(map(re.escape, part.split())) for part in text.split("\ufffd"))
        + r"(?!\w)"
    )
    x0, top, x1, bottom = item.bbox
    if text == "\ufffd":
        if x0 < x1 and top < bottom:
            candidate = (
                page.crop((max(0, x0 - 1), max(0, top - 1), min(page.width, x1 + 1), min(page.height, bottom + 1)))
                .extract_text()
                .strip()
            )
            if re.fullmatch(_SYMBOL, candidate):
                return candidate
        return None
    hits: list[str] = [
        hit["text"]
        for hit in page.search(pattern, return_chars=False)
        if min(bottom, hit["bottom"]) > max(top, hit["top"]) and min(x1, hit["x1"]) > max(x0, hit["x0"])
    ]
    if len(set(hits)) == 1:
        return hits[0]
    if x0 < x1 and top < bottom:
        crop: str = page.crop(
            (max(0, x0 - 1), max(0, top - 2), min(page.width, x1 + 1), min(page.height, bottom + 2))
        ).extract_text()
        candidates = {match.group().strip() for match in pattern.finditer(crop)}
        if len(candidates) == 1:
            return candidates.pop()
    return None


def repair_text(root: Path, relative: PurePosixPath, sha256: str, pieces: list[Piece]) -> tuple[list[Piece], int]:
    affected: dict[int, list[Piece]] = defaultdict(list)
    for piece in pieces:
        if "\ufffd" in piece.text:
            affected[piece.page].append(piece)
    if not affected:
        return pieces, 0
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or path.relative_to(root).parts[0] != relative.parts[0]:
        raise PlanMismatch(f"PDF text repair source resolves outside its approved folder: {relative}")
    repaired = {}
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise PlanMismatch(f"PDF text repair source differs from its approved fingerprint: {relative}")
        stream.seek(0)
        reader = PdfReader(stream)
        raw = {page: normalize_space(reader.pages[page - 1].extract_text()) for page in affected}
        stream.seek(0)
        with pdfplumber.open(stream, pages=sorted(affected)) as pdf:
            for page in pdf.pages:
                for item in affected[page.page_number]:
                    text = normalize_space(item.text)
                    digital = _source_span(text, page, item)
                    read_by = "pdfplumber"
                    if digital is None and text != "\ufffd":
                        pattern = r"(?<!\w)" + _SYMBOL.join(map(re.escape, text.split("\ufffd"))) + r"(?!\w)"
                        matches = set(re.findall(pattern, raw[item.page]))
                        if len(matches) == 1:
                            digital, read_by = matches.pop(), "pypdf"
                    if digital is None:
                        continue
                    # These two memo fonts encode the pictured square/arrow as an unmapped CID.
                    if re.search(_CID, digital):
                        if relative.name.startswith("FR Info_2016_003_") and item.kind == "list_item":
                            digital = re.sub(_CID, "▪", digital)
                        elif relative.name.startswith("FR_Info_2020_005 ") and item.page == 2:
                            digital = re.sub(_CID, "→", digital)
                        else:
                            continue
                    repaired[item.order_no] = replace(item, text=normalize_space(digital), read_by=read_by)
    return [repaired.get(piece.order_no, piece) for piece in pieces], len(repaired)
