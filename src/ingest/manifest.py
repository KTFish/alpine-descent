"""Inventory the corpus and make reproducible file and page decisions."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from itertools import groupby
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

from docx import Document
from lingua import LanguageDetector, LanguageDetectorBuilder
from pydantic import BaseModel, ValidationError
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from src.ingest.db import open_index
from src.ingest.metadata import (
    DOC_TYPES,
    PlanMismatch,
    Warranty,
    document_metadata,
    signed_dop_dates,
    warranty_metadata,
)

OCR_CHAR_LIMIT = 50
_CACHE_FORMAT = "v2-pypdf-fonts"
_KEPT_LANGUAGES = {"DE", "EN", "FR", "IT"}
_DOP_LANGUAGES = {3: "EN", 4: "DE", 5: "FR", 6: "IT"}
_DIFFERENT_MEMOS = {"2021_001", "2021_002", "2021_004"}
_EQUIVALENT_MEMOS = {"2021_003", "2021_005"}


@dataclass
class FileEntry:
    paths: list[PurePosixPath]
    sha256: str
    reason: str
    facts: PdfFacts | None = None
    pages: list[PageDecision] = field(default_factory=list)
    footer: str = ""
    warranty: Warranty | None = None
    template_id: str | None = None
    alias_reasons: dict[PurePosixPath, str] = field(default_factory=dict)

    @property
    def path(self) -> PurePosixPath:
        return self.paths[0]

    @property
    def doc_id(self) -> str:
        return self.sha256[:16]


class PageFacts(BaseModel):
    chars: int | None
    text_hash: str | None = None
    language: str | None = None
    confidence: float | None = None
    error: str | None = None


class PdfFacts(BaseModel):
    pages: list[PageFacts] = []
    repeated_lines: list[tuple[str, int, int]] = []
    signed_dates: list[str] = []
    comparison_text: str = ""
    error: str | None = None


@dataclass
class PageDecision:
    number: int
    read: bool
    reason: str
    facts: PageFacts
    same_as: tuple[str, int] | None = None


def _name_words(value: str) -> str:
    return re.sub(r"[ _-]+", " ", value.casefold())


def _memo_names(paths: list[PurePosixPath], root: Path) -> tuple[set[PurePosixPath], list[str]]:
    fr_paths = [p for p in paths if p.parts[0] == "FR Infos"]
    nonempty = {p.parts[:3] for p in fr_paths}
    matches: dict[tuple[str, ...], list[PurePosixPath]] = defaultdict(list)
    for path in fr_paths:
        if len(path.parts) != 4 or path.suffix.lower() != ".pdf":
            continue
        folder = path.parent.name
        memo = re.search(r"\bfr[ _-]info\b", path.stem.replace("_", " "), re.IGNORECASE)
        named_like_folder = "2019_005" <= folder[:8] <= "2020_001" and _name_words(path.stem) == _name_words(folder)
        if memo or named_like_folder:
            matches[path.parts[:3]].append(path)
    for folder_parts in sorted(nonempty):
        if len(matches[folder_parts]) != 1:
            examples = [p.name for p in fr_paths if p.parts[:3] == folder_parts and p.suffix.lower() == ".pdf"]
            raise PlanMismatch(f"Expected one FR Info memo in {'/'.join(folder_parts)}. Found {examples!r}.")
    empty = sorted(
        folder.relative_to(root).as_posix()
        for folder in (root / "FR Infos").glob("*/*")
        if folder.is_dir() and folder.relative_to(root).parts not in nonempty
    )
    return {values[0] for values in matches.values()}, empty


def _path_reason(path: PurePosixPath, memos: set[PurePosixPath]) -> str:
    group = path.parts[0]
    suffix = path.suffix.lower()
    if group == "FR Infos":
        if path in memos or suffix in {".xlsx", ".srt"}:
            return "selected"
        if suffix == ".docx" and path.with_suffix(".pdf") in memos:
            return "compare_memo"
        return "fr_info_attachment"
    if group == "DISCLAIMER_READ_FIRST.txt":
        return "dataset_disclaimer"
    expected = {"FR Images": {".jpg", ".jpeg"}, "isoweld Pull-through Values": {".xlsx"}}
    if group not in DOC_TYPES or suffix not in expected.get(group, {".pdf"}):
        raise PlanMismatch(f"No manifest keep rule covers {path.as_posix()}.")
    return "selected"


def _inventory(root: Path) -> tuple[list[FileEntry], Counter[str], list[str]]:
    if not root.is_dir():
        raise PlanMismatch("The corpus root resolved by the gate does not exist.")
    paths = sorted(
        PurePosixPath(path.relative_to(root).as_posix())
        for folder in root.iterdir()
        if folder.name.casefold() != "practice_set"
        for path in (folder.rglob("*") if folder.is_dir() else (folder,))
        if not path.name.casefold().startswith("sfs_test_set_5.") and path.is_file()
    )
    if not paths:
        raise PlanMismatch("No input files were found in the corpus.")
    memos, empty = _memo_names(paths, root)
    groups: dict[str, list[tuple[PurePosixPath, str]]] = defaultdict(list)
    reasons: Counter[str] = Counter()
    for path in paths:
        reason = _path_reason(path, memos)
        with (root / path).open("rb") as stream:
            groups[hashlib.file_digest(stream, "sha256").hexdigest()].append((path, reason))
        reasons[reason] += 1
    entries = []
    for digest, aliases in groups.items():
        aliases.sort(key=lambda item: (item[1] not in {"selected", "compare_memo"}, item[0]))
        entries.append(
            FileEntry([path for path, _reason in aliases], digest, aliases[0][1], alias_reasons=dict(aliases[1:]))
        )
    return sorted(entries, key=lambda entry: entry.path), reasons, empty


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_space(text: str) -> str:
    return " ".join(text.split())


def _page_language(text: str, detector: LanguageDetector) -> tuple[str | None, float | None]:
    if sum(letter.isalpha() for letter in text) < OCR_CHAR_LIMIT:
        return None, None
    scores = detector.compute_language_confidence_values(text)
    if len(scores) < 2:
        return None, None
    best, runner_up = scores[:2]
    if best.value < 0.9 or best.value - runner_up.value < 0.25:
        return None, best.value
    return best.language.iso_code_639_1.name, best.value


def _inspect_pdf(path: Path, group: str, compare: bool, detector: LanguageDetector | None) -> PdfFacts:
    facts = PdfFacts()
    comparison = []
    dates: set[str] = set()
    repeated: dict[str, list[int]] = defaultdict(list)
    try:
        with path.open("rb") as stream:
            for number, page in enumerate(PdfReader(stream).pages, start=1):
                try:
                    text = page.extract_text()
                except (PyPdfError, ValueError, KeyError, TypeError, OSError) as exc:
                    facts.pages.append(PageFacts(chars=None, error=type(exc).__name__))
                    continue
                normalized = normalize_space(text)
                language, confidence = _page_language(normalized, detector) if detector else (None, None)
                facts.pages.append(
                    PageFacts(
                        chars=len(text.strip()),
                        text_hash=_hash(normalized) if len(normalized) > 200 else None,
                        language=language,
                        confidence=confidence,
                    )
                )
                if compare:
                    comparison.append(text)
                if group == "DoPs" and number <= 6:
                    dates.update(signed_dop_dates(text))
                for line in {normalize_space(line) for line in text.splitlines()} - {""}:
                    repeated[line].append(number)
    except (PyPdfError, ValueError, KeyError, TypeError, OSError) as exc:
        facts.error = type(exc).__name__
    facts.repeated_lines = sorted(
        (_hash(line), appearances[0], len(appearances))
        for line, appearances in repeated.items()
        if len(appearances) >= 3 and 5 * len(appearances) >= 3 * len(facts.pages)
    )
    facts.comparison_text = "\f".join(comparison)
    facts.signed_dates = sorted(dates)
    return facts


def _write(path: Path, content: str) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False, encoding="utf-8", mode="w", newline="") as temp:
        temp.write(content)
        tmp_path = Path(temp.name)
    try:
        tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)


def _load_facts(root: Path, cache: Path, entries: list[FileEntry]) -> int:
    cached = 0
    detector: LanguageDetector | None = None
    compared = {entry.path.with_suffix(".pdf") for entry in entries if entry.reason == "compare_memo"}
    for entry in entries:
        path = entry.path
        if path.suffix.lower() != ".pdf":
            continue
        group = path.parts[0]
        compare = group == "Warranties" or any(alias in compared for alias in entry.paths)
        profile = "manual" if group == "Operating instructions" else "dop" if group == "DoPs" else "pdf"
        destination = cache / f"{entry.sha256}-{profile}{'-compare' if compare else ''}.json"
        try:
            entry.facts = PdfFacts.model_validate_json(destination.read_text(encoding="utf-8"))
            cached += 1
        except (FileNotFoundError, UnicodeDecodeError, ValidationError):
            if profile == "manual" and detector is None:
                detector = LanguageDetectorBuilder.from_all_languages().build()
            entry.facts = _inspect_pdf(root / path, group, compare, detector if profile == "manual" else None)
            if entry.facts.error is None and all(page.error is None for page in entry.facts.pages):
                _write(destination, entry.facts.model_dump_json())
        expected_pages = {"DoPs": ("DoP", 21), "Warranties": ("Warranty", 2)}.get(group)
        if expected_pages and entry.facts.error is None:
            kind, expected = expected_pages
            if len(entry.facts.pages) != expected:
                raise PlanMismatch(f"{kind} {path} has {len(entry.facts.pages)} pages. The rule expects {expected}.")
    return cached


def _compare_memos(root: Path, entries: list[FileEntry]) -> list[str]:
    by_path = {path: entry for entry in entries for path in entry.paths}
    report = []
    for entry in entries:
        if entry.reason != "compare_memo":
            continue
        pdf = by_path[entry.path.with_suffix(".pdf")]
        match_id = entry.path.parent.name[:8]
        if match_id not in _DIFFERENT_MEMOS | _EQUIVALENT_MEMOS or pdf.facts is None or not pdf.facts.comparison_text:
            raise PlanMismatch(f"No reviewed DOCX/PDF decision available for {entry.path}.")
        with (root / entry.path).open("rb") as stream:
            docx = Document(stream)
        paragraphs = [p.text for p in docx.paragraphs]
        paragraphs.extend(cell.text for table in docx.tables for row in table.rows for cell in row.cells)
        footers = [p.text for section in docx.sections for p in section.footer.paragraphs]
        footers.extend(
            cell.text
            for section in docx.sections
            for table in section.footer.tables
            for row in table.rows
            for cell in row.cells
        )
        entry.footer = "\n".join(footers)
        docx_words = re.findall(r"\w+", "\n".join(paragraphs + footers).casefold())
        pdf_words = re.findall(r"\w+", pdf.facts.comparison_text.casefold())
        similarity = SequenceMatcher(None, docx_words, pdf_words, autojunk=False).ratio()
        entry.reason = f"same_text_as_pdf {pdf.doc_id}" if match_id in _EQUIVALENT_MEMOS else "memo_docx_additional"
        report.append(f"{match_id} · word sequence similarity {similarity:.1%} · {entry.reason}")
    return report


def _warranty_words(text: str, product: str | None) -> tuple[str, ...]:
    text = re.sub(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)", "", text)
    if product:
        code = re.escape(product)
        code = re.sub(r"(?<=\d)(?:\\[.]|_|,)(?=\d)", "[.,_]", code)
        code = re.sub(r"(?<!\[.,)_", "[/_-]", code)
        code = re.sub(r"(?<=\d)[×x](?=\d)", "[×x]", code, flags=re.IGNORECASE)
        text = re.sub(rf"(?<![^\W_]){code}(?![^\W_])", "<PRODUCT>", text, flags=re.IGNORECASE)
    return tuple(text.split())


def _warranty_templates(entries: list[FileEntry]) -> tuple[dict[str, FileEntry], list[str]]:
    groups: dict[str, list[FileEntry]] = defaultdict(list)
    for entry in entries:
        if entry.path.parts[0] != "Warranties":
            continue
        entry.warranty = warranty_metadata(entry.path)
        groups[entry.warranty.template_id].append(entry)
    templates: dict[str, FileEntry] = {}
    outliers = []
    for template_id, group in sorted(groups.items()):
        variants: dict[tuple[str, ...], list[FileEntry]] = defaultdict(list)
        for entry in group:
            assert entry.facts is not None and entry.warranty is not None
            words = _warranty_words(entry.facts.comparison_text, entry.warranty.product)
            if words and (entry.warranty.product is None or any("<PRODUCT>" in word for word in words)):
                variants[words].append(entry)
        if variants:
            words, matches = max(variants.items(), key=lambda variant: len(variant[1]))
            if sum(len(members) == len(matches) for members in variants.values()) > 1:
                raise PlanMismatch(f"Warranty template {template_id} has tied texts, including {matches[0].path}.")
            example = matches[0]
            templates[template_id] = example
            for entry in matches:
                entry.template_id = template_id
                entry.reason = "warranty_template_example" if entry is example else "warranty_template_match"
            for entry in group:
                if entry.template_id is None:
                    assert entry.facts is not None and entry.warranty is not None
                    other_words = _warranty_words(entry.facts.comparison_text, entry.warranty.product)
                    diff = SequenceMatcher(None, words, other_words, autojunk=False)
                    changed = sum((b - a) + (d - c) for op, a, b, c, d in diff.get_opcodes() if op != "equal")
                    outliers.append(f"{entry.path.as_posix()} · {template_id} · {changed} word edits")
                    entry.reason = "warranty_text_differs"
        else:
            raise PlanMismatch(f"No readable example for {template_id}, including {group[0].path}.")
    return templates, outliers


def _page_decisions(
    entries: list[FileEntry], approve_manual_skips: bool
) -> list[tuple[PurePosixPath, int, str, float]]:
    manual_review = []
    canonical: dict[str, tuple[str, int]] = {}
    for entry in entries:
        if entry.facts is None:
            continue
        group = entry.path.parts[0]
        for number, facts in enumerate(entry.facts.pages, start=1):
            reason = "ocr" if facts.chars is not None and facts.chars < OCR_CHAR_LIMIT else "selected"
            read = True
            if group == "DoPs":
                facts.language = _DOP_LANGUAGES.get(number)
                if number == 1 or number > 6:
                    read, reason = False, "dop_cover" if number == 1 else "other_language"
            if entry.reason in {"fr_info_attachment", "warranty_template_match"}:
                read, reason = False, entry.reason
            elif read and facts.error:
                reason = "pdf_text_error"
            if group == "Operating instructions" and facts.language and facts.language not in _KEPT_LANGUAGES:
                assert facts.confidence is not None
                manual_review.append((entry.path, number, facts.language, facts.confidence))
                read, reason = (False, "other_language") if approve_manual_skips else (True, "language_review_pending")
            same_as = None
            if read and facts.text_hash and entry.reason != "warranty_template_example":
                first = canonical.setdefault(facts.text_hash, (entry.doc_id, number))
                if first[0] != entry.doc_id:
                    same_as = first
            entry.pages.append(PageDecision(number, read, reason, facts, same_as))
    return manual_review


def _save(connection: sqlite3.Connection, entries: list[FileEntry], templates: dict[str, FileEntry]) -> None:
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "DELETE FROM documents WHERE doc_id NOT IN (SELECT value FROM json_each(?))",
            (json.dumps([entry.doc_id for entry in entries]),),
        )
        for entry in entries:
            facts = entry.facts
            metadata = document_metadata(
                entry.path,
                signed_dates=facts.signed_dates if facts else [],
                footer=entry.footer,
                warranty=entry.warranty,
            )
            status = "read"
            reason = entry.reason
            if facts is not None and facts.error:
                status, reason = "skipped", f"pdf_error {facts.error}"
            elif reason in {"fr_info_attachment", "dataset_disclaimer"} or reason.startswith("same_text_as_pdf "):
                status = "skipped"
            elif facts is not None and not any(page.read for page in entry.pages) and entry.warranty is None:
                status, reason = "skipped", "no_selected_pages"
            path_decisions = {entry.path.as_posix(): {"status": status, "reason": reason}}
            for alias, alias_reason in entry.alias_reasons.items():
                path_decisions[alias.as_posix()] = {
                    "status": "skipped",
                    "reason": "same_file" if alias_reason in {"selected", "compare_memo"} else alias_reason,
                }
            connection.execute(
                """
                INSERT INTO documents (doc_id, file_paths, sha256, doc_type, title, language, doc_date, date_source,
                    version, page_count, status, note, product_codes, metadata_notes, path_decisions)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (sha256) DO UPDATE SET file_paths=excluded.file_paths, doc_type=excluded.doc_type,
                    title=excluded.title, language=excluded.language, doc_date=excluded.doc_date,
                    date_source=excluded.date_source, version=excluded.version, page_count=excluded.page_count,
                    status=excluded.status, note=excluded.note, product_codes=excluded.product_codes,
                    metadata_notes=excluded.metadata_notes, path_decisions=excluded.path_decisions
                """,
                (
                    entry.doc_id,
                    json.dumps([path.as_posix() for path in entry.paths], ensure_ascii=False),
                    entry.sha256,
                    metadata.doc_type,
                    metadata.title,
                    metadata.language,
                    metadata.doc_date,
                    metadata.date_source,
                    metadata.version,
                    len(entry.pages) if facts and not facts.error else None,
                    status,
                    reason,
                    json.dumps(metadata.product_codes, ensure_ascii=False),
                    json.dumps(metadata.notes),
                    json.dumps(path_decisions, ensure_ascii=False),
                ),
            )
        connection.execute("DELETE FROM pages")
        connection.executemany(
            "INSERT INTO pages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (
                    entry.doc_id,
                    page.number,
                    "read" if page.read else "skipped",
                    page.reason,
                    *(page.same_as or (None, None)),
                    page.facts.language,
                    page.facts.confidence,
                    page.facts.chars,
                    page.facts.text_hash,
                )
                for entry in entries
                for page in entry.pages
            ),
        )
        connection.execute("DELETE FROM repeated_lines")
        connection.executemany(
            "INSERT INTO repeated_lines VALUES (?, ?, ?, ?)",
            ((entry.doc_id, *line) for entry in entries if entry.facts for line in entry.facts.repeated_lines),
        )
        for template_id, example in templates.items():
            warranty = example.warranty
            assert warranty is not None
            scope = "welding" if warranty.family == "welding" else "product"
            connection.execute(
                """
                INSERT INTO warranty_templates VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (template_id) DO UPDATE SET example_doc_id=excluded.example_doc_id
                """,
                (template_id, warranty.years, warranty.edition, scope, example.doc_id),
            )
        for entry in entries:
            warranty = entry.warranty
            if warranty is not None:
                connection.execute(
                    """
                    INSERT INTO warranties (doc_id, product_code, family, years, edition_date, template_id)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (doc_id) DO UPDATE SET template_id=excluded.template_id
                    """,
                    (
                        entry.doc_id,
                        warranty.product,
                        warranty.family,
                        warranty.years,
                        warranty.edition,
                        entry.template_id,
                    ),
                )


def _ranges(numbers: list[int]) -> str:
    ranges = []
    for _, group in groupby(enumerate(numbers), key=lambda pair: pair[1] - pair[0]):
        run = [number for _, number in group]
        ranges.append(str(run[0]) if len(run) == 1 else f"{run[0]}-{run[-1]}")
    return ";".join(ranges)


def _write_csv(path: Path, entries: list[FileEntry]) -> None:
    from io import StringIO

    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["sha256", "path", "page_range", "pages_under_50_chars"])
    for entry in entries:
        selected = [page.number for page in entry.pages if page.read]
        if selected and entry.facts is not None and entry.facts.error is None:
            short_pages = sum(
                page.read and page.facts.chars is not None and page.facts.chars < OCR_CHAR_LIMIT for page in entry.pages
            )
            writer.writerow([entry.sha256, entry.path.as_posix(), _ranges(selected), short_pages])
    _write(path, stream.getvalue())


def build_manifest(root: Path, output: Path, *, approve_manual_skips: bool = False) -> bool:
    reports = output / "reports"
    cache = output / "manifest-cache" / _CACHE_FORMAT
    reports.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    report = ["# Phase 1 — Manifest", ""]
    try:
        entries, path_reasons, empty = _inventory(root)
        report.append(f"- File paths: {sum(path_reasons.values()):,}. Unique fingerprints: {len(entries):,}.")
        report.append(
            f"- Duplicate files: {sum(len(entry.paths) - 1 for entry in entries):,} extra copies in "
            f"{sum(len(entry.paths) > 1 for entry in entries):,} groups."
        )
        report.append(f"- FR Infos attachments: {path_reasons['fr_info_attachment']:,} paths.")
        report.append(f"- PDF scans loaded from fingerprint cache: {_load_facts(root, cache, entries):,}.")
        memo_comparisons = _compare_memos(root, entries)
        templates, outliers = _warranty_templates(entries)
        manual_review = _page_decisions(entries, approve_manual_skips)
    except PlanMismatch as exc:
        _write(reports / "phase1.md", "\n".join([*report, "", "## Stop for review", "", str(exc), ""]))
        raise
    with closing(open_index(output / "sfs.sqlite")) as connection:
        _save(connection, entries, templates)
        file_skips = connection.execute("SELECT note, count(*) FROM documents WHERE status='skipped' GROUP BY note")
        file_skip_counts = sorted((str(reason), int(count)) for reason, count in file_skips)
        read_documents = int(connection.execute("SELECT count(*) FROM documents WHERE status='read'").fetchone()[0])
        repeated_lines = int(connection.execute("SELECT count(*) FROM repeated_lines").fetchone()[0])
    _write_csv(output / "manifest.csv", entries)
    counts: Counter[tuple[bool, str]] = Counter((page.read, page.reason) for entry in entries for page in entry.pages)
    kept = sum(count for (read, _), count in counts.items() if read)
    projected = kept if approve_manual_skips else kept - counts[True, "language_review_pending"]
    linked_pages = sum(page.same_as is not None for entry in entries for page in entry.pages)
    by_folder: dict[str, Counter[str]] = defaultdict(Counter)
    for entry in entries:
        if entry.facts is not None:
            folder = by_folder[entry.path.parts[0]]
            folder["pages"] += len(entry.pages)
            folder["selected"] += sum(page.read for page in entry.pages)
            folder["review"] += sum(page.reason == "language_review_pending" for page in entry.pages)
    raw_pages = sum(len(entry.pages) * len(entry.paths) for entry in entries)
    pdf_errors = [f"{entry.path} · {entry.facts.error}" for entry in entries if entry.facts and entry.facts.error]
    page_errors = [
        f"{entry.path} p. {page.number} · {page.facts.error}"
        for entry in entries
        for page in entry.pages
        if page.facts.error
    ]
    report.extend(
        [
            f"- PDF pages selected: **{kept:,} of {sum(counts.values()):,}** across unique PDF fingerprints.",
            f"- PDF pages across all source paths, including byte-identical files: **{raw_pages:,}**.",
            f"- Projected selected pages after manual language review: **{projected:,}**.",
            "- Approved operating-instruction language skips applied: "
            f"{len(manual_review) if approve_manual_skips else 0:,}.",
            f"- Matching pages in different documents kept with cross-references: {linked_pages:,}.",
            f"- Selected documents, including non-PDFs and warranty records: {read_documents:,}.",
            f"- PDFs in the Docling manifest: {sum(any(page.read for page in entry.pages) for entry in entries):,}.",
            f"- Repeated PDF lines marked: {repeated_lines:,}.",
            f"- PDF pages under 50 characters: {
                sum(
                    page.facts.chars is not None and page.facts.chars < OCR_CHAR_LIMIT
                    for entry in entries
                    for page in entry.pages
                ):,}.",
            f"- Warranty files: {sum(entry.warranty is not None for entry in entries):,}. "
            f"Templates: {len(templates):,}. Full-read outliers: {len(outliers):,}.",
            f"- Empty FR Infos folders: {', '.join(empty) or 'none'}.",
            "",
            "## PDF pages by source folder",
            "",
            "| Folder | Unique PDF pages | Selected | Pending language review |",
            "|---|---:|---:|---:|",
            *(
                f"| {folder} | {stats['pages']:,} | {stats['selected']:,} | {stats['review']:,} |"
                for folder, stats in sorted(by_folder.items())
            ),
            "",
            "## File skips by reason",
            "",
            *(f"- {reason}: {count:,}" for reason, count in file_skip_counts),
            "",
            "## PDF page decisions by reason",
            "",
            *(
                f"- {'Read' if read else 'Skip'} · {reason}: {count:,}"
                for (read, reason), count in sorted(counts.items())
            ),
            "",
            "## FR Info comparisons",
            "",
            *(f"- {line}" for line in memo_comparisons),
            "",
            "## Warranty outliers",
            "",
            *(f"- {line}" for line in outliers or ["None"]),
            "",
            "## PDF inspection errors",
            "",
            *(f"- {line}" for line in (pdf_errors + page_errors) or ["None"]),
            "",
            "## Operating instructions language review",
            "",
            "Candidate skips require Lingua confidence ≥ 0.90 and a gap ≥ 0.25 to the next language, on pages "
            "with at least 50 letters. Other pages are retained. Review isoweld-B candidates first.",
            "",
            *[
                f"- {path.name} p. {page} · {language} · {confidence:.3f}"
                for path, page, language, confidence in manual_review
            ],
            "",
        ]
    )
    _write(reports / "phase1.md", "\n".join(report))
    return not (pdf_errors or page_errors)
