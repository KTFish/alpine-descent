"""Phase 7 source-page checks against the training and extra practice sets."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from src.ingest.manifest import _write
from src.ingest.metadata import PlanMismatch


@dataclass(frozen=True)
class Citation:
    source: str
    page: int
    facts: tuple[str, ...]


_BS = "BS-6.1_Product Sheet_EN_V3.01.pdf"
_OVERVIEW = "System and Product Overview_FR fastening systems"
_CATALOGUE = "SFS_Flachdach_Katalog_2025_DE_WEB"
_CITATIONS = {
    "FS-003": (Citation(_BS, 2, ("35", "300", "2156413", "PU: 500", "PU: 1000")),),
    "FS-004": (Citation(_OVERVIEW, 1, ("isofast", "isotak", "isoweld", "seam fastening", "field fastening")),),
    "FS-006": (Citation("Knauf_Aquapanel_en.pdf", 2, ("isotak", "12,5 mm", "6,0 mm", "recommended to pre-drill")),),
    "FS-009": (Citation(_BS, 5, ("300", "700", "500 W", "18 V", "2,5 Ah", "impact")),),
    "FS-017": (Citation(_BS, 2, ("2155075",)),),
    "FS-030": (Citation(_OVERVIEW, 1, ("fastener", "sleeve", "stress plate")),),
    "FS-032": (
        Citation(_OVERVIEW, 1, ("concrete",)),
        Citation(_BS, 1, ("steel", "timber")),
    ),
    "FS-X01": (
        Citation(
            "FI-R-20n_Product Sheet_EN_V3.01.pdf", 3, ("DT-4,8", "DT-S-4,8", "TI-T25-6,3", "TIA-T25-6,3", "TS-6,0")
        ),
        Citation(_CATALOGUE, 192, ("Beton TI-T25-6,3 FI-P-16,0 FI-R-20n",)),
        Citation("FI-P-16.0_Product Sheet_EN_V3.01", 2, ("FI-P-16,0-TPO", "TPO/FPO", "1326162")),
    ),
    "FS-X02": (Citation(_CATALOGUE, 11, ("isofast", "isotak", "TIA", "BSA")),),
    "FS-X03": (Citation(_CATALOGUE, 11, ("isofast", "isotak", "TIA", "BSA")),),
    "FS-X04": (Citation("FR_Info 2022_003 isotak sleeves", 2, ("open flame", "no negative influence", "warranties")),),
    "FS-X05": (Citation(_CATALOGUE, 203, ("IF/IG-C-82×40", "auf harten Untergründen", "100", "1756723")),),
    "FS-X06": (Citation(_CATALOGUE, 139, ("1814780", "FI-R-20×70n", "Länge L [mm]: 70", "1.500")),),
    "FS-X07": (
        Citation(_CATALOGUE, 12, ("TI-6,3", "Beton")),
        Citation(_OVERVIEW, 1, ("DT-4,8", "DT-6,3", "DT-S-4,8", "TI-T25-6,3", "TIA-T25-6,3", "ACS-N-6,1", "TS-6,0")),
    ),
    "FS-X08": (Citation("ETA 23-0859-v2", 4, ("Durocoat", "Chrome 6 free")),),
    "FS-X09": (
        Citation(
            "TIA-T25-6.3_Product Sheet",
            2,
            (
                "RP50n",
                "RP75n",
                "Sleeve length [mm]: 210",
                "TIA-T25-6,3×90 CL min. [mm]: 220",
                "TIA-T25-6,3×90 CL max. [mm]: 255",
            ),
        ),
        Citation("TIA-T25-6.3_Product Sheet", 2, ("TIA-T25-6,3×90", "1748379", "250")),
    ),
    "FS-X10": (
        Citation(_CATALOGUE, 121, ("FI-Magnetset", "10")),
        Citation("Tools_and_Accessories_V2.05", 16, ("FI-MAGNET SET", "1330067")),
    ),
}
_PRACTICE = ("SFS_training_set_10.jsonl", "SFS_extra_training_set_10.jsonl")


def _canon(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    text = re.sub(r"(?<=\d)[._](?=\d)", ",", text)
    text = re.sub(r"(?<=\d)\s*[x×*]\s*(?=\d)", "×", text)
    return " ".join(text.replace("‐", "-").replace("‑", "-").split())


def _contains(text: str, fact: str) -> bool:
    expected = re.escape(_canon(fact))
    return bool(re.search(rf"(?<!\w){expected}(?!\w|[.,]\d)", _canon(text)))


def _page_results(db: sqlite3.Connection, cite: Citation) -> tuple[str, tuple[str, ...]]:
    docs = [
        (doc, json.loads(paths)[0])
        for doc, paths in db.execute(
            "SELECT doc_id,file_paths FROM documents WHERE status='read' AND instr(lower(file_paths), lower(?)) > 0",
            (cite.source,),
        )
        if str(json.loads(paths)[0]).lower().endswith(".pdf")
    ]
    if len(docs) != 1:
        return f"{cite.source} p. {cite.page} · {len(docs)} matching PDF sources", cite.facts
    doc_id, path = docs[0]
    pieces = db.execute(
        "SELECT text FROM text_pieces WHERE doc_id=? AND page=? ORDER BY order_no", (doc_id, cite.page)
    ).fetchall()
    text = "\n".join(part for (part,) in pieces)
    missing = tuple(fact for fact in cite.facts if not _contains(text, fact))
    return f"`{path}` p. {cite.page}", missing


def _pack_trap(db: sqlite3.Connection) -> bool:
    rows = db.execute(
        """
        SELECT t.text FROM text_pieces t JOIN documents d USING(doc_id)
        WHERE d.title='BS-6.1_Product Sheet_EN_V3.01' AND t.page=2 AND t.kind='table_row'
        """
    ).fetchall()
    for length in (35, 50, 60, 70, 80, 300):
        matched = [row for (row,) in rows if _contains(row, f"Product code: BS-6,1×{length}")]
        expected = 1000 if length < 80 else 500
        if len(matched) != 1 or not _contains(matched[0], f"PU: {expected}"):
            return False
    return True


def _reviewed_rows(db: sqlite3.Connection) -> bool:
    def rows(source: str) -> list[dict[str, str]]:
        return [
            dict(field.split(": ", 1) for field in value.split(" | ") if ": " in field)
            for (value,) in db.execute(
                "SELECT t.text FROM text_pieces t JOIN documents d USING(doc_id) "
                "WHERE instr(d.title,?)>0 AND t.page=2 AND t.kind='table_row'",
                (source,),
            )
        ]

    knauf = {
        (row.get("Membrane"), row.get("Fastener material")): (
            row.get("Cover board 6,0 mm / Roof board –"),
            row.get("Cover board 12,5 mm / Roof board –"),
        )
        for row in rows("Knauf_Aquapanel")
        if row.get("Fastening system", "").startswith("isotak")
    }
    expected_knauf = {
        (membrane, material): (six_mm, "Yes")
        for material in ("Carbon steel", "Stainless steel")
        for membrane, six_mm in (("without", "No"), ("with", "Yes*"))
    }
    ranges = {
        int(row["Sleeve length [mm]"]): row
        for row in rows("TIA-T25-6.3_Product Sheet")
        if row.get("Sleeve type") == "RP50n, RP75n"
    }
    tia_options = set()
    for sleeve, row in ranges.items():
        for fastener in (70, 90, 120, 150):
            start = row.get(f"TIA-T25-6,3×{fastener} CL min. [mm]", "")
            end = row.get(f"TIA-T25-6,3×{fastener} CL max. [mm]", "")
            if start.isdecimal() and end.isdecimal() and int(start) <= 250 <= int(end):
                tia_options.add((fastener, sleeve))
    return knauf == expected_knauf and {(70, 240), (90, 210), (120, 180), (150, 150)} <= tia_options


def check_phase7(index: Path, repo: Path) -> bool:
    if not (index / "sfs.sqlite").is_file():
        raise PlanMismatch("Phase 7 requires the populated SQLite database.")
    ids = [
        json.loads(line)["ID"]
        for name in _PRACTICE
        for line in (repo / "practice_set" / name).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(ids) != 20 or len(set(ids)) != len(ids) or _CITATIONS.keys() - set(ids):
        raise PlanMismatch("The approved training and extra practice IDs do not match the evidence checklist.")
    counts: Counter[str] = Counter()
    evidence = []
    with closing(sqlite3.connect((index / "sfs.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for question in ids:
            if question not in _CITATIONS:
                counts["not checkable"] += 1
                evidence.append(f"- **{question}** · No positive fact with a cited page to verify.")
                continue
            results = [_page_results(db, cite) for cite in _CITATIONS[question]]
            failed = any(missing for _, missing in results)
            counts["missing evidence" if failed else "matched cited anchors"] += 1
            detail = " · ".join(
                f"{path} ({'missing ' + ', '.join(missing) if missing else 'matched'})" for path, missing in results
            )
            evidence.append(f"- **{question}** · {detail}")
        trap = _pack_trap(db)
        reviewed_rows = _reviewed_rows(db)
        integrity = db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        integrity = integrity and db.execute("PRAGMA foreign_key_check").fetchone() is None
        statistics = (
            db.execute("SELECT status,count(*) FROM documents GROUP BY status ORDER BY status").fetchall(),
            db.execute("SELECT decision,reason,count(*) FROM pages GROUP BY decision,reason ORDER BY 1,2").fetchall(),
            db.execute("SELECT kind,count(*) FROM text_pieces GROUP BY kind ORDER BY kind").fetchall(),
        )
        pending_changes = db.execute("SELECT count(*) FROM product_changes WHERE checked_by_hand=0").fetchone()[0]
    reports = index / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Phase 7 — Ingest verification",
        "",
        "This run checks evidence in SQLite against ten training and ten extra practice questions.",
        "Matching anchors on a cited page measures evidence availability.",
        "",
        f"- SQLite integrity and foreign keys · {'passed' if integrity else 'failed'}.",
        f"- BS-6,1 pack-unit trap · {'passed' if trap else 'failed'}.",
        f"- Reviewed Knauf and TIA row checks · {'passed' if reviewed_rows else 'failed'}.",
        f"- Cited anchors matched · {counts['matched cited anchors']}.",
        f"- Cited anchors missing · {counts['missing evidence']}.",
        f"- Questions without cited positive evidence · {counts['not checkable']}.",
        f"- Product changes awaiting hand review · {pending_changes}. [Phase 5](phase5.md)",
        "- The reviewed table corrections and all four hardboard worksheets are applied. ETA p. 33 remains held.",
        "- Missing-text, skip and warranty-outlier observations remain in the earlier reports.",
        *(
            ["- [Eight priority pages for visual table review](phase7-review/table-review.html)"]
            if (reports / "phase7-review" / "table-review.html").is_file()
            else []
        ),
        "- [Selected-table review sample](phase4-table-sample.html) · [Supersession hand-check list](phase6.md)",
        "",
        "## Question checks",
        "",
        *evidence,
        "",
        "## Reviewed citation scope",
        "",
        "- **FS-006** · The cited Knauf rows cover both membrane conditions and retain the pre-drilling footnote. "
        "[Source and worksheet](phase2-hardboard/)",
        "- **FS-X05** · German catalogue p. 203 describes the convex IF/IG-C-82×40 plate for hard substrates. "
        "The specific Aquapanel application is unsupported.",
        "- **FS-X09** · TIA p. 2 gives CL 220–255 mm for the 90 mm fastener with the 210 mm sleeve. "
        "Four printed options for CL 250 mm are 70+240, 90+210, 120+180 and 150+150 mm.",
        "",
        "## Counts",
        "",
        *(f"- Documents · {status} · {number}" for status, number in statistics[0]),
        *(f"- Pages · {decision} · {reason} · {number}" for decision, reason, number in statistics[1]),
        *(f"- Pieces · {kind} · {number}" for kind, number in statistics[2]),
    ]
    _write(reports / "phase7.md", "\n".join([*lines, ""]))
    return integrity and trap and reviewed_rows and not counts["missing evidence"] and not pending_changes
