"""Run the non-PDF readers against the approved Phase 1 manifest."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

from src.ingest.db import open_index
from src.ingest.metadata import PlanMismatch
from src.ingest.readers import (
    UNCACHED_FORMULA,
    NonPdfPiece,
    docx_issue_dates,
    read_docx,
    read_image_name,
    read_srt,
    read_xlsx,
)

_READ_BY = {
    ".docx": "python-docx",
    ".xlsx": "openpyxl",
    ".srt": "srt_reader",
    ".jpg": "filename",
    ".jpeg": "filename",
}
_FOLDERS = {
    ".docx": {"FR Infos"},
    ".xlsx": {"FR Infos", "isoweld Pull-through Values"},
    ".srt": {"FR Infos"},
    ".jpg": {"FR Images"},
    ".jpeg": {"FR Images"},
}
_PLACEHOLDER = "no_spoken_narration"
_ERROR_PREFIX = "phase3_error: "


def _allowed_path(path: PurePosixPath) -> bool:
    return (
        len(path.parts) >= 2
        and path.parts[0] in _FOLDERS.get(path.suffix.lower(), set())
        and all(part.casefold() != "practice_set" and part != ".." and "\\" not in part for part in path.parts)
        and not path.name.casefold().startswith("sfs_test_set_5.")
    )


def _source_file(root: Path, rel: PurePosixPath, sha256: str) -> Path:
    path = (root / rel).resolve(strict=True)
    if not path.is_relative_to(root) or not _allowed_path(PurePosixPath(path.relative_to(root).as_posix())):
        raise PlanMismatch(f"Approved non-PDF source resolves outside its allowed folder: {rel}")
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != sha256:
        raise PlanMismatch(f"Source fingerprint differs from the approved manifest: {rel}")
    return path


def _record_docx_date(db: sqlite3.Connection, doc: sqlite3.Row, pieces: list[NonPdfPiece]) -> str | None:
    if doc["date_source"] in {"filename", "folder"} and doc["doc_date"]:
        return None
    statements = [(piece.location, dates) for piece in pieces if (dates := docx_issue_dates(piece.text))]
    candidates = {value for _, dates in statements for value in dates}
    notes = json.loads(doc["metadata_notes"])
    if len(candidates) == 1:
        if any(";footer=" in location for location, _ in statements):
            source = "docx_footer"
        elif any(";header=" in location for location, _ in statements):
            source = "docx_header"
        else:
            source = "docx_body"
        value = candidates.pop()
        notes.pop("doc_date", None)
        issue = None
    else:
        source = "none"
        value = None
        issue = (
            f"conflicting stated issue dates ({', '.join(sorted(candidates))})"
            if candidates
            else "no explicitly stated full issue date found"
        )
        notes["doc_date"] = issue
    db.execute(
        "UPDATE documents SET doc_date=?, date_source=?, metadata_notes=? WHERE doc_id=?",
        (value, source, json.dumps(notes, ensure_ascii=False), doc["doc_id"]),
    )
    return issue


def _store_pieces(db: sqlite3.Connection, doc: sqlite3.Row, reader: str, pieces: list[NonPdfPiece]) -> None:
    doc_id = doc["doc_id"]
    db.executemany(
        """
        INSERT INTO text_pieces
            (piece_id, doc_id, location, order_no, kind, heading, text, language, product_codes, read_by)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            (
                f"{doc_id}_nonpdf_{order}",
                doc_id,
                piece.location,
                order,
                piece.kind,
                piece.heading,
                piece.text,
                doc["language"],
                json.dumps(piece.product_codes, ensure_ascii=False),
                reader,
            )
            for order, piece in enumerate(pieces, 1)
        ),
    )


def _record_image_codes(db: sqlite3.Connection, doc: sqlite3.Row, piece: NonPdfPiece) -> None:
    notes = json.loads(doc["metadata_notes"])
    notes.pop("product_codes", None)
    db.execute(
        "UPDATE documents SET product_codes=?, metadata_notes=? WHERE doc_id=?",
        (json.dumps(piece.product_codes, ensure_ascii=False), json.dumps(notes, ensure_ascii=False), doc["doc_id"]),
    )


def _approved_documents(db: sqlite3.Connection) -> list[tuple[sqlite3.Row, PurePosixPath, str]]:
    db.row_factory = sqlite3.Row
    documents = []
    seen: dict[str, str] = {}
    for doc in db.execute("SELECT * FROM documents ORDER BY doc_id"):
        for path, decision in json.loads(doc["path_decisions"]).items():
            rel = PurePosixPath(path)
            if decision["status"] != "read" or rel.suffix.lower() not in _READ_BY:
                continue
            if (
                not _allowed_path(rel)
                or rel.as_posix() != path
                or path not in json.loads(doc["file_paths"])
                or (rel.suffix.lower() == ".docx" and decision["reason"] != "memo_docx_additional")
            ):
                raise PlanMismatch(f"Non-PDF manifest selection contradicts the keep rule: {path}")
            if other := seen.get(doc["doc_id"]):
                raise PlanMismatch(f"One non-PDF fingerprint has multiple approved primary paths: {other} and {path}")
            seen[doc["doc_id"]] = path
            documents.append((doc, rel, decision["reason"]))
    if not documents:
        raise PlanMismatch("The SQLite manifest contains no approved non-PDF inputs.")
    return documents


def _write_report(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, encoding="utf-8", mode="w", newline="") as stream:
        stream.write("\n".join([*lines, ""]))
        temporary = Path(stream.name)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def build_phase3(root: Path, output: Path) -> bool:
    report_path = output / "reports" / "phase3.md"
    report = ["# Phase 3 — Non-PDF readers", ""]
    inputs: Counter[str] = Counter()
    paths: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    skipped: list[str] = []
    errors: list[str] = []
    unknown: list[str] = []
    cached = 0
    try:
        if not (output / "sfs.sqlite").is_file():
            raise PlanMismatch("The approved Phase 1 SQLite manifest is missing.")
        if not root.is_dir():
            raise PlanMismatch("The corpus root resolved by the gate does not exist.")
        root = root.resolve()
        with closing(open_index(output / "sfs.sqlite")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for doc, rel, original_reason in _approved_documents(db):
                reader = _READ_BY[rel.suffix.lower()]
                inputs[reader] += 1
                paths[reader] += len(json.loads(doc["file_paths"]))
                doc_id = doc["doc_id"]
                existing = db.execute(
                    "SELECT location, kind, text FROM text_pieces WHERE doc_id=? AND read_by=? ORDER BY order_no",
                    (doc_id, reader),
                ).fetchall()
                try:
                    source = _source_file(root, rel, doc["sha256"])
                    reuse = bool(existing) and not doc["note"].startswith(_ERROR_PREFIX)
                    if reader == "filename":
                        pieces = list(read_image_name(rel))
                        reuse = len(existing) == 1 and existing[0]["text"] == pieces[0].text
                    elif reuse:
                        pieces = [NonPdfPiece(row["text"], row["location"], row["kind"]) for row in existing]
                    elif reader == "srt_reader" and doc["status"] == "skipped" and doc["note"] == _PLACEHOLDER:
                        pieces = None
                    elif reader == "srt_reader":
                        pieces = read_srt(source)
                    elif reader == "python-docx":
                        pieces = list(read_docx(source))
                    else:
                        pieces = list(read_xlsx(source))
                    if pieces == []:
                        raise ValueError("no readable content")
                except PlanMismatch:
                    raise
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    errors.append(f"`{rel.as_posix()}` — {message}")
                    db.execute("DELETE FROM text_pieces WHERE doc_id=? AND read_by=?", (doc_id, reader))
                    db.execute(
                        "UPDATE documents SET status='skipped', note=? WHERE doc_id=?",
                        (_ERROR_PREFIX + message, doc_id),
                    )
                    continue
                if pieces is None:
                    db.execute("UPDATE documents SET status='skipped', note=? WHERE doc_id=?", (_PLACEHOLDER, doc_id))
                    alias_count = len(json.loads(doc["file_paths"]))
                    skipped.append(f"`{rel.as_posix()}` — {alias_count} source paths")
                    continue
                if reuse:
                    cached += 1
                else:
                    db.execute("DELETE FROM text_pieces WHERE doc_id=? AND read_by=?", (doc_id, reader))
                    _store_pieces(db, doc, reader, pieces)
                if reader == "filename" and (not reuse or not json.loads(doc["product_codes"])):
                    _record_image_codes(db, doc, pieces[0])
                if doc["status"] != "read" or doc["note"] != original_reason:
                    db.execute("UPDATE documents SET status='read', note=? WHERE doc_id=?", (original_reason, doc_id))
                if reader == "python-docx" and (issue := _record_docx_date(db, doc, pieces)):
                    unknown.append(f"`{rel.as_posix()}` — {issue}")
                formulas = sum(piece.text.count(UNCACHED_FORMULA) for piece in pieces)
                if formulas:
                    unknown.append(f"`{rel.as_posix()}` — {formulas} formula cells with no cached value")
                totals[reader] += len(pieces)
                kinds.update(piece.kind for piece in pieces)
    except PlanMismatch as exc:
        _write_report(report_path, [*report, "## Stop for review", "", str(exc)])
        raise

    report.extend(
        [
            "| Reader | Approved fingerprints | Source paths including aliases | Pieces |",
            "|---|---:|---:|---:|",
            *(f"| {reader} | {inputs[reader]} | {paths[reader]} | {totals[reader]} |" for reader in sorted(inputs)),
            f"| **Total** | **{inputs.total()}** | **{paths.total()}** | **{totals.total()}** |",
            "",
            f"Reused pieces for {cached} previously processed fingerprints.",
            "",
            "## Pieces by kind",
            "",
            *(f"- `{kind}` — {count}" for kind, count in sorted(kinds.items())),
            "",
            "## Skips and errors",
            "",
            f"- Fingerprints skipped for `{_PLACEHOLDER}` — {len(skipped)}",
            *(f"  - {entry}" for entry in skipped),
            f"- Reader errors — {len(errors)}",
            *(f"  - {entry}" for entry in errors),
            "",
            "## Unresolved values",
            "",
            *(f"- {entry}" for entry in unknown or ["None."]),
        ]
    )
    _write_report(report_path, report)
    return not errors
