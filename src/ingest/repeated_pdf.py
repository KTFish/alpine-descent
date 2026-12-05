"""Resolve Phase 1 repeated digital lines to selected PDF pages and geometry."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pdfplumber
from pypdf import PdfReader
from src.ingest.manifest import normalize_space
from src.ingest.metadata import PlanMismatch
from src.ingest.pdf_tables import Bbox


@dataclass(frozen=True)
class RepeatedLine:
    digest: str
    text: str
    page: int
    count: int
    bbox: Bbox | None


def repeated_pattern(text: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, text.split())) + r"(?!\w)")


def read_repeated_lines(
    root: Path, relative: PurePosixPath, sha256: str, approved: dict[int, str | None], marks: dict[str, tuple[int, int]]
) -> list[RepeatedLine]:
    if not marks:
        return []
    path = (root / relative).resolve(strict=True)
    if (
        not path.is_relative_to(root)
        or path.relative_to(root).parts[0] != relative.parts[0]
        or path.name.casefold().startswith("sfs_test_set_5.")
        or any(part.casefold() == "practice_set" for part in path.relative_to(root).parts)
    ):
        raise PlanMismatch(f"Repeated-line source resolves outside its approved folder: {relative}")
    first_pages = {first for first, _ in marks.values() if first in approved}
    later = {key for key, (first, _) in marks.items() if first not in approved}
    hits: dict[str, tuple[int, str]] = {}
    by_page: dict[int, list[str]] = defaultdict(list)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise PlanMismatch(f"Repeated-line source differs from the approved fingerprint: {relative}")
        stream.seek(0)
        reader = PdfReader(stream)
        for number in approved:
            if number not in first_pages and not later:
                continue
            for line in reader.pages[number - 1].extract_text().splitlines():
                text = normalize_space(line)
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
                if digest not in hits and digest in marks and (digest in later or marks[digest][0] == number):
                    hits[digest] = (number, text)
                    by_page[number].append(digest)
                    later.discard(digest)
        if not hits:
            return []
        stream.seek(0)
        output = []
        with pdfplumber.open(stream, pages=sorted(by_page)) as pdf:
            for page in pdf.pages:
                for digest in by_page[page.page_number]:
                    number, text = hits[digest]
                    matches = page.search(repeated_pattern(text), return_chars=False)
                    box = None
                    if len(matches) == 1:
                        match = matches[0]
                        box = (match["x0"], match["top"], match["x1"], match["bottom"])
                    output.append(RepeatedLine(digest, text, number, marks[digest][1], box))
    return output
