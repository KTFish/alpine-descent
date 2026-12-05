"""Load the curated supersession CSV (SFS_DERIVED_DIR/curated/supersession.csv) into the `supersession` table.

The CSV itself is SFS-derived and lives outside the repo. This loader is generic:
- resolves memo_id -> doc_id of the main memo and takes effective_date from `docs` (memo date printed on p1)
- verifies each row against the memo text layer: a given quote must be a whitespace-normalised substring of the
  given page; rows without page/quote get them filled by searching the memo pages for the codes / SAP numbers.
  Rows that cannot be confirmed are kept but flagged in scope_note and logged to validation_log.
- change_type 'doc_supersede' rows (old_code/new_code = memo ids 'YYYY_NNN') set docs.superseded_by on the old memo;
  memos whose text says 'replaces FR Info YYYY/NNN' are linked the same way (generic detection).

Run alone:  uv run python -m src.sfs_assistant.ingest.load_supersession [--write-back]
"""

from __future__ import annotations

import csv
import re
import sqlite3
import sys
from typing import Any

from ..config import SETTINGS
from ..core import codes
from . import doc_rules, schema

CSV_PATH = SETTINGS.derived_dir / "curated" / "supersession.csv"
COLUMNS = [
    "memo_id",
    "effective_date",
    "change_type",
    "old_code",
    "new_code",
    "old_sap",
    "new_sap",
    "attribute",
    "old_value",
    "new_value",
    "scope_note",
    "doc_id",
    "page",
    "quote",
]
UNVERIFIED = "[unverified: not found in memo text layer]"
_REPLACES = re.compile(r"replac\w*\s+(?:the\s+)?(?:FR[\s\-]?Info\s*)(?:No\.\s*)?(\d{1,4}\s*/\s*\d{1,4})", re.I)


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _memo_docs(con: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    out = {}
    for r in con.execute("SELECT * FROM docs WHERE role='memo'"):
        mid = doc_rules.norm_memo_id(r["title"])
        if mid:
            out[mid] = r
    return out


def _pages(con: sqlite3.Connection, doc_id: str) -> list[sqlite3.Row]:
    return list(
        con.execute("SELECT page_pdf, page_printed, text FROM pages WHERE doc_id=? ORDER BY page_pdf", (doc_id,))
    )


def _find_quote(pages: list[sqlite3.Row], terms: list[str]) -> tuple[int | None, str]:
    """Best page + a short quote (<=200 chars) containing the first matching term (code-key or digit match)."""
    terms = [t for t in terms if t and t.strip()]
    if not terms:
        return None, ""
    keys = [codes.key(t) for t in terms]
    best: tuple[int, int, str] | None = None  # (n_terms_hit, page, quote)
    for pg in pages:
        lines = pg["text"].split("\n")
        lkeys = [codes.key(ln) for ln in lines]
        hits = [k for k in keys if any(k in lk for lk in lkeys)]
        if not hits:
            continue
        idx = next(i for i, lk in enumerate(lkeys) if any(k in lk for k in hits))
        quote = " ".join(ln.strip() for ln in lines[max(0, idx - 1) : idx + 2])
        quote = re.sub(r"\s+", " ", quote)[:200]
        if best is None or len(hits) > best[0]:
            best = (len(hits), pg["page_printed"] or pg["page_pdf"], quote)
    return (best[1], best[2]) if best else (None, "")


def read_csv() -> list[dict[str, str]]:
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as f:
        return [{c: (row.get(c) or "").strip() for c in COLUMNS} for row in csv.DictReader(f)]


def load(con: sqlite3.Connection, write_back: bool = False) -> dict[str, Any]:
    rows = read_csv()
    memos = _memo_docs(con)
    log: list[tuple] = []
    out: list[tuple] = []
    stats = {"rows": len(rows), "verified": 0, "unverified": 0, "doc_links": 0}
    sup_links: dict[str, str] = {}  # old doc_id -> new doc_id

    for row in rows:
        mid = doc_rules.norm_memo_id(row["memo_id"]) or row["memo_id"]
        row["memo_id"] = mid
        memo = memos.get(mid) if mid else None
        if memo is None and not mid and row["doc_id"]:
            # a change marked in a product sheet, not in a memo ("*Discontinued" next to a successor): the row
            # names its own doc; no memo date (the sheet's date is not the change date)
            doc = con.execute("SELECT * FROM docs WHERE doc_id=? AND role!='excluded'", (row["doc_id"],)).fetchone()
            if doc is None:
                log.append(("supersession", row["doc_id"], None, "error", "doc not found", row["old_code"]))
                continue
            memo = {"doc_id": doc["doc_id"], "effective_date": None}
        if memo is None:
            log.append(("supersession", None, None, "error", f"memo {mid} not found", row["old_code"]))
            continue
        row["doc_id"] = row["doc_id"] or memo["doc_id"]
        if memo["effective_date"]:
            if row["effective_date"] and row["effective_date"] != memo["effective_date"]:
                log.append(
                    (
                        "supersession",
                        memo["doc_id"],
                        None,
                        "warn",
                        f"effective_date {row['effective_date']} -> {memo['effective_date']} (from docs)",
                        mid,
                    )
                )
            row["effective_date"] = memo["effective_date"]

        if row["change_type"] == "doc_supersede":
            old_mid, new_mid = doc_rules.norm_memo_id(row["old_code"]), doc_rules.norm_memo_id(row["new_code"])
            if old_mid in memos and new_mid in memos:
                sup_links[memos[old_mid]["doc_id"]] = memos[new_mid]["doc_id"]

        pages = _pages(con, row["doc_id"])
        verified = False
        if row["quote"]:
            want = _norm_ws(row["quote"])
            cand = [p for p in pages if not row["page"] or str(p["page_printed"]) == row["page"]]
            hit = next((p for p in cand if want in _norm_ws(p["text"])), None)
            if hit:
                verified = True
                row["page"] = str(hit["page_printed"])
        else:
            terms = [row["old_code"], row["new_code"], row["old_sap"], row["new_sap"]]
            if row["change_type"] == "doc_supersede":
                terms = [row["old_value"], row["new_value"], row["attribute"]]
            page, quote = _find_quote(pages, terms)
            if page is not None:
                row["page"], row["quote"] = str(page), quote
                verified = True
        if verified:
            stats["verified"] += 1
            row["scope_note"] = row["scope_note"].replace(UNVERIFIED, "").strip()
        else:
            stats["unverified"] += 1
            if UNVERIFIED not in row["scope_note"]:
                row["scope_note"] = (row["scope_note"] + " " + UNVERIFIED).strip()
            log.append(
                (
                    "supersession",
                    row["doc_id"],
                    None,
                    "warn",
                    f"{mid}: row not verified in text layer",
                    f"{row['change_type']} {row['old_code']} -> {row['new_code']}",
                )
            )

        is_doc = row["change_type"] == "doc_supersede"
        out.append(
            (
                mid,
                row["effective_date"],
                row["change_type"],
                row["old_code"],
                None if is_doc or not row["old_code"] else codes.key(row["old_code"]),
                row["new_code"],
                None if is_doc or not row["new_code"] else codes.key(row["new_code"]),
                row["old_sap"],
                row["new_sap"],
                row["attribute"],
                row["old_value"],
                row["new_value"],
                row["scope_note"],
                row["doc_id"],
                int(row["page"]) if row["page"].isdigit() else None,
                row["quote"],
            )
        )

    # generic: 'replaces FR Info YYYY/NNN' in memo text
    for mid, memo in memos.items():
        for pg in _pages(con, memo["doc_id"]):
            for m in _REPLACES.finditer(pg["text"]):
                old = doc_rules.norm_memo_id(m.group(1))
                if old and old in memos and old != mid:
                    sup_links.setdefault(memos[old]["doc_id"], memo["doc_id"])

    with con:
        con.execute("DELETE FROM supersession")
        con.execute("DELETE FROM validation_log WHERE tbl='supersession'")
        con.executemany(
            "INSERT INTO supersession(memo_id,effective_date,change_type,old_code,old_key,new_code,new_key,old_sap,"
            "new_sap,attribute,old_value,new_value,scope_note,doc_id,page,quote) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            out,
        )
        for old, new in sup_links.items():
            con.execute("UPDATE docs SET superseded_by=? WHERE doc_id=? AND superseded_by IS NULL", (new, old))
        con.executemany(
            "INSERT INTO validation_log(tbl,doc_id,page,severity,message,payload) VALUES (?,?,?,?,?,?)", log
        )
    stats["doc_links"] = len(sup_links)

    if write_back:
        with CSV_PATH.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows(rows)
    return stats


def main() -> None:
    con = schema.connect(SETTINGS.db_path, create=True)
    con.execute("PRAGMA busy_timeout=60000")
    stats = load(con, write_back="--write-back" in sys.argv)
    print(stats)
    for r in con.execute("SELECT severity, message, payload FROM validation_log WHERE tbl='supersession'"):
        print(" ", r["severity"], r["message"], r["payload"])


if __name__ == "__main__":
    main()
