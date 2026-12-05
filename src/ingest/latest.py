"""Phase 6 exact-evidence supersession and the remaining hand-check list."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from src.common.codes import key
from src.ingest.db import open_index
from src.ingest.manifest import _write, normalize_space
from src.ingest.metadata import PlanMismatch

_FM_ID = re.compile(r"FM CoC_(\d+|PR\d+)_", re.I)
_BODY_ID = re.compile(r"Approval Identification:\s*(?:0*)(PR\d+|\d+)", re.I)
_CLASS = re.compile(r"FM Approvals Class:\s*(\d+)", re.I)
_FR_ISSUE = re.compile(r"^(20\d{2})[-_](\d{3})")
_REPLACES = re.compile(r"\bThis FR Info replaces the FR Info (20\d{2})[/_-](\d{3})\b", re.I)
_VERSION = re.compile(r"\d+(?:\.\d+)*")
_REVIEWED_FM = {
    "3019615": ("2005-03-30", "TPP dropped, as covered in FR Info 2016/019"),
    "3024098": ("2006-03-13", "printed approval class changed from 4470 to 4450"),
    "3050150": ("2016-06-07", "the later certificate lists the isoweld components"),
    "3052877": ("2014-06-16", "for IRD-82×40, historic Dekfast #14/Bauder approval report retained"),
}


@dataclass(frozen=True)
class Edition:
    doc: str
    path: PurePosixPath
    kind: str
    date: str | None
    version: str | None
    language: str | None
    codes: tuple[str, ...]


@dataclass(frozen=True)
class Supersession:
    older: Edition
    newer: Edition
    reason: str


@dataclass(frozen=True)
class Certificate:
    number: str
    approval_class: str
    scope_text: str
    scope_keys: frozenset[str]


def _fm_scope(scope: str) -> frozenset[str]:
    return frozenset(
        key(re.sub(r"\s+(?:fasteners?|stress plate)$", "", part.strip(), flags=re.I))
        for part in re.split(r",(?!\d)|\band\b", scope, flags=re.I)
        if part.strip()
    )


def _certificate(ed: Edition, db: sqlite3.Connection) -> Certificate | None:
    filename = _FM_ID.match(ed.path.name)
    if filename is None:
        return None
    text = "\n".join(
        value
        for (value,) in db.execute(
            """
            SELECT text FROM text_pieces WHERE doc_id=? AND page=1 AND kind NOT IN ('table','table_row')
            ORDER BY order_no
            """,
            (ed.doc,),
        )
    )
    approval = _BODY_ID.search(text)
    approval_class = _CLASS.search(text)
    scope = re.search(r"issued for the following:\s+(.+?)\s+Prepared for:", text, re.I | re.S)
    if approval is None or approval_class is None or scope is None or filename[1].upper() != approval[1].upper():
        return None
    printed = normalize_space(scope[1])
    return Certificate(filename[1].upper(), approval_class[1], printed, _fm_scope(printed))


def _newest(
    editions: list[Edition],
    rank: dict[str, tuple[int, ...] | str],
    reason: str,
    review: list[str],
) -> list[Supersession]:
    newest = max(rank.values())
    current = [ed for ed in editions if rank[ed.doc] == newest]
    if len(current) > 1:
        review.append(f"{reason} has a tied newest edition. " + " · ".join(f"`{ed.path}`" for ed in current))
        return []
    return [Supersession(ed, current[0], reason) for ed in editions if ed.doc != current[0].doc]


def _fm_supersession(editions: list[Edition], db: sqlite3.Connection, review: list[str]) -> list[Supersession]:
    result = []
    groups: dict[str, list[tuple[Edition, Certificate | None]]] = defaultdict(list)
    for ed in (e for e in editions if e.kind == "fm_certificate"):
        filename_id = _FM_ID.match(ed.path.name)
        if filename_id:
            groups[filename_id[1]].append((ed, _certificate(ed, db)))
    for number, group in sorted(groups.items()):
        if number in _REVIEWED_FM:
            older_date, reason = _REVIEWED_FM[number]
            older = [ed for ed, cert in group if ed.date == older_date and cert]
            newer = [ed for ed, cert in group if ed.date == "2022-06-06" and cert]
            if len(older) != 1 or len(newer) != 1:
                raise PlanMismatch(f"FM {number} is missing one of its reviewed editions.")
            result.append(Supersession(older[0], newer[0], f"FM {number}, reviewed: {reason}"))
            continue
        if number == "PR471770":
            if len(group) != 2 or any(ed.date not in {"2025-07-21", "2025-11-24"} for ed, _ in group):
                raise PlanMismatch("The FM PR471770 editions differ from the review.")
            continue
        if len(group) < 2:
            continue
        proved: dict[tuple[str, frozenset[str]], list[Edition]] = defaultdict(list)
        for ed, certificate in group:
            if certificate and ed.date:
                proved[(certificate.approval_class, certificate.scope_keys)].append(ed)
        if len(proved) != 1 or sum(map(len, proved.values())) != len(group):
            descriptions = [
                f"`{ed.path}` p. 1 ({ed.date or 'date unresolved'}, "
                f"class {cert.approval_class}, scope “{cert.scope_text}”)"
                if cert
                else f"`{ed.path}` (scope unresolved)"
                for ed, cert in group
            ]
            review.append(f"FM {number} · " + " · ".join(descriptions))
        for matched in proved.values():
            if len(matched) > 1:
                ranking: dict[str, tuple[int, ...] | str] = {ed.doc: ed.date or "" for ed in matched}
                result.extend(
                    _newest(matched, ranking, f"FM {number}, identical printed product scope and class", review)
                )
    return result


def _eta_supersession(editions: list[Edition], db: sqlite3.Connection) -> list[Supersession]:
    newer = [ed for ed in editions if re.match(r"ETA[ _-]+23[-_ ]?0859", ed.path.name, re.I)]
    older = [ed for ed in editions if re.match(r"ETA[ _-]+08[-_ ]?0262", ed.path.name, re.I)]
    marked = db.execute(
        "SELECT 1 FROM text_pieces t JOIN documents d USING(doc_id) "
        "WHERE d.doc_type='fr_info' AND instr(d.file_paths, '2024_002')>0 AND t.page=2 "
        "AND instr(t.text, 'previous ETA-08/0262')>0 LIMIT 1"
    ).fetchone()
    if len(newer) != 1 or not marked:
        raise PlanMismatch("The ETA replacement needs FR Info 2024/002 p. 2 and the manifest's current ETA.")
    return [Supersession(ed, newer[0], "ETA-23/0859 replaces ETA-08/0262; FR Info 2024/002 p. 2") for ed in older]


def _fr_supersession(editions: list[Edition], db: sqlite3.Connection, review: list[str]) -> list[Supersession]:
    memos: dict[str, list[Edition]] = defaultdict(list)
    for ed in editions:
        if (
            ed.kind == "fr_info"
            and ed.path.suffix.lower() == ".pdf"
            and len(ed.path.parts) >= 4
            and (issue_match := _FR_ISSUE.match(ed.path.parts[2]))
        ):
            memos[f"{issue_match[1]}/{issue_match[2]}"].append(ed)
    result = []
    for issue, docs in sorted(memos.items()):
        for newer in docs:
            for page, piece, text in db.execute(
                "SELECT page,piece_id,text FROM text_pieces WHERE doc_id=? AND kind IN ('paragraph','list_item')",
                (newer.doc,),
            ):
                match = _REPLACES.search(normalize_space(text))
                if not match:
                    continue
                replaced = f"{match[1]}/{match[2]}"
                older = memos.get(replaced, [])
                if issue > replaced and len(older) == len(docs) == 1:
                    result.append(
                        Supersession(
                            older[0], newer, f"FR Info {issue} p. {page} explicitly replaces {replaced} · `{piece}`"
                        )
                    )
                else:
                    review.append(
                        f"FR Info {issue} p. {page} names {replaced}. Resolve the source editions before applying."
                    )
    return result


def _version_supersession(editions: list[Edition], review: list[str]) -> list[Supersession]:
    groups: dict[tuple[str, str, str], list[Edition]] = defaultdict(list)
    for ed in editions:
        if (
            ed.kind in {"product_sheet", "dop"}
            and ed.version
            and _VERSION.fullmatch(ed.version)
            and ed.language
            and len(ed.codes) == 1
        ):
            groups[(ed.kind, ed.language, ed.codes[0])].append(ed)
    result = []
    for (kind, lang, product), group in sorted(groups.items()):
        if len(group) > 1:
            ranks: dict[str, tuple[int, ...] | str] = {
                ed.doc: tuple(map(int, (ed.version or "").split("."))) for ed in group
            }
            result.extend(_newest(group, ranks, f"{product}, {kind}, {lang}, version comparison", review))
    return result


def _warranty_supersession(
    editions: dict[str, Edition], db: sqlite3.Connection, review: list[str]
) -> list[Supersession]:
    groups: dict[tuple[str, int, str], list[Edition]] = defaultdict(list)
    ranks: dict[str, tuple[int, ...] | str] = {}
    for doc, code, years, family, date in db.execute(
        "SELECT doc_id,product_code,years,family,edition_date FROM warranties WHERE product_code IS NOT NULL"
    ):
        groups[(code, years, family)].append(editions[doc])
        ranks[doc] = date
    result = []
    for (code, years, _), group in sorted(groups.items()):
        if {ranks[e.doc] for e in group} == {"2022-04", "2025-10"}:
            result.extend(
                _newest(group, ranks, f"{code}, {years}-year warranty, identical product across editions", review)
            )
    return result


def build_latest(index: Path) -> bool:
    db_path = index / "sfs.sqlite"
    if not db_path.is_file():
        raise PlanMismatch("Phase 6 requires a Phase 5 SQLite database.")
    review: list[str] = []
    with closing(open_index(db_path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM products LIMIT 1").fetchone():
            raise PlanMismatch("Run product normalization before supersession.")
        editions = [
            Edition(doc, PurePosixPath(json.loads(paths)[0]), kind, date, version, language, tuple(json.loads(codes)))
            for doc, paths, kind, date, version, language, codes in db.execute(
                """
                SELECT doc_id,file_paths,doc_type,doc_date,version,language,product_codes
                FROM documents WHERE status='read' ORDER BY file_paths
                """
            )
        ]
        plans = [
            *_fm_supersession(editions, db, review),
            *_fr_supersession(editions, db, review),
            *_eta_supersession(editions, db),
            *_version_supersession(editions, review),
            *_warranty_supersession({ed.doc: ed for ed in editions}, db, review),
        ]
        by_old: dict[str, Supersession] = {}
        for plan in plans:
            if plan.older.doc in by_old and by_old[plan.older.doc].newer.doc != plan.newer.doc:
                raise PlanMismatch(f"Conflicting exact supersession evidence for {plan.older.path}.")
            by_old[plan.older.doc] = plan
        applied = []
        for plan in by_old.values():
            existing = db.execute("SELECT superseded_by FROM documents WHERE doc_id=?", (plan.older.doc,)).fetchone()[0]
            if existing not in {None, plan.newer.doc}:
                review.append(f"`{plan.older.path}` already has a different supersession link. Review both decisions.")
                continue
            db.execute(
                "UPDATE documents SET is_latest=0,superseded_by=? WHERE doc_id=?", (plan.newer.doc, plan.older.doc)
            )
            if plan.older.kind == "warranty":
                db.execute("UPDATE warranties SET is_latest=0 WHERE doc_id=?", (plan.older.doc,))
            applied.append(plan)
    reports = index / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Phase 6 — Supersession",
        "",
        f"{len(applied)} exact links applied. {len(review)} groups or conflicts for hand check.",
        "",
        "## Exact links",
        "",
        *(f"- `{p.older.path}` → `{p.newer.path}` · {p.reason}" for p in applied),
        "",
        "## Hand-check list",
        "",
        *(f"- {line}" for line in review or ["None."]),
        "",
        "The historical PDF pieces and exact source paths remain available for citations.",
        "",
        "Both FM PR471770 certificates remain current for their respective products.",
        "FR Info 2024/002 p. 2 confirms ETA-23/0859 replaces ETA-08/0262. "
        "The approved manifest excludes the older attachment copies from search.",
    ]
    _write(reports / "phase6.md", "\n".join([*lines, ""]))
    return True
