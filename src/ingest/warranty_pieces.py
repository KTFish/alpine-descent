"""Extract the printed scope and term from each warranty's own first page."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import pdfplumber
from src.ingest.manifest import _warranty_words, normalize_space
from src.ingest.metadata import PlanMismatch
from src.ingest.pdf_tables import Bbox

if TYPE_CHECKING:
    from pdfplumber.page import Page


_SCOPE = re.compile(
    r"This\s+limited\s+warranty\s+declaration\s+(?:"
    r"is\s+in\s+regard\s+to\s+.*?[“”\"«»]the\s+Product[“”\"«»]\."
    r"|applies\s+to\s+the\s+welding\s+.*?conditions\s+listed\s+below\.)",
    re.IGNORECASE | re.DOTALL,
)
_TERM = re.compile(
    r"The\s+period\s+of\s+warranty\s+is\s+(?:ten|fifteen|twenty)\s+\((10|15|20)\)\s+"
    r"years\s+and\s+starts\s+on\s+the\s+date\s+of\s+"
    r"(?:pur(?:-\s*)?chase\s+by\s+the\s+direct\s+purchaser|welding)\.",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class WarrantyQuote:
    scope: str
    term: str
    bbox: Bbox


def _quote_from_column(column: Page, product: str | None, years: int) -> WarrantyQuote | None:
    scopes = column.search(_SCOPE, return_chars=False)
    terms = column.search(_TERM, return_chars=False)
    if len(scopes) != 1 or len(terms) != 1:
        return None
    scope, term = scopes[0], terms[0]
    scope_text = scope["text"]
    term_text = term["text"]
    match = _TERM.fullmatch(term_text)
    if match is None or int(match[1]) != years or scope["bottom"] > term["top"]:
        return None
    if product:
        if "<PRODUCT>" not in " ".join(_warranty_words(scope["text"], product)):
            return None
    elif "welding" not in normalize_space(scope_text).casefold():
        return None
    return WarrantyQuote(
        scope_text,
        term_text,
        (min(scope["x0"], term["x0"]), scope["top"], max(scope["x1"], term["x1"]), term["bottom"]),
    )


def read_warranty_quote(
    root: Path, relative: PurePosixPath, sha256: str, product: str | None, years: int, edition: str
) -> WarrantyQuote:
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or path.relative_to(root).parts[0] != "Warranties":
        raise PlanMismatch(f"Warranty resolves outside its source folder: {relative}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise PlanMismatch(f"Warranty fingerprint differs from the approved manifest: {relative}")
        stream.seek(0)
        with pdfplumber.open(stream, pages=[1]) as pdf:
            page = pdf.pages[0]
            left, top, right, bottom = page.bbox
            middle = (left + right) / 2
            # The 2022 edition places English on the right; later editions use the left on page 1.
            bounds = (middle, top, right, bottom) if edition == "2022-04" else (left, top, middle, bottom)
            if quote := _quote_from_column(page.crop(bounds), product, years):
                return quote
    raise ValueError(f"Page 1 has no unique English scope and term matching {product or 'welding'} / {years} years")
