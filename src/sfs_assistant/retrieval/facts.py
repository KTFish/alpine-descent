"""SQL fact access with provenance. Every returned row can be turned into a citable Source.

Used by the deterministic template path, the premise check (G2) and to add table rows to RAG evidence.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from functools import lru_cache
from typing import Any

from ..config import SETTINGS
from ..core import codes
from ..core.types import Source
from ..ingest.schema import connect

_local = threading.local()


def db() -> sqlite3.Connection:
    con = getattr(_local, "con", None)
    if con is None:
        con = connect(SETTINGS.db_path)
        _local.con = con
    return con


def _q(sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    try:
        return list(db().execute(sql, args))
    except sqlite3.OperationalError as exc:
        # a missing table only means the DB is not built yet; anything else (bad column, syntax) is a bug: raise
        if "no such table" in str(exc):
            return []
        raise


@lru_cache(maxsize=4096)
def doc_meta(doc_id: str) -> dict[str, Any]:
    rows = _q("SELECT * FROM docs WHERE doc_id=?", (doc_id,))
    return dict(rows[0]) if rows else {"doc_id": doc_id, "title": doc_id, "version": None, "doc_date": None, "path": None}


def source_for(doc_id: str, page: int | None, page_pdf: int | None = None) -> Source:
    m = doc_meta(doc_id)
    title = m.get("title") or doc_id
    lang = (m.get("lang") or "en").lower()
    p_word = "S." if lang == "de" and "katalog" in title.lower() else "p."
    parts = [title]
    if m.get("version") and str(m["version"]).lower() not in title.lower():  # "ETA-23/0859 v2, v2" otherwise
        parts.append(str(m["version"]))
    elif m.get("doc_date") and m.get("family") in {"hardboard", "fr_info", "eta"}:
        parts.append(str(m["doc_date"]))
    label = ", ".join(parts) + (f", {p_word} {page}" if page else "")
    return Source(
        doc_id=doc_id,
        label=label,
        page=page,
        page_pdf=page_pdf or page,
        path=m.get("path"),
        doc_date=m.get("effective_date") or m.get("doc_date"),
        version=m.get("version"),
    )


# ---------------- vocabulary ----------------


@lru_cache(maxsize=1)
def code_index() -> codes.CodeIndex:
    ci = codes.CodeIndex()
    for r in _q("SELECT product_code, family_code FROM product_range WHERE valid=1"):
        ci.add(r["product_code"], r["family_code"])
    for r in _q("SELECT DISTINCT family_code FROM product_range"):
        ci.add(r["family_code"])
    for r in _q("SELECT product_code FROM cat_article WHERE product_code IS NOT NULL"):
        ci.add(r["product_code"])
    for sql in (
        "SELECT DISTINCT partner_code AS c FROM combine_with",
        # first code of an "A / B" sheet title ("SF-4,8" of "SF-4,8 / SF-M-4,8" was unknown, loop round 28)
        "SELECT DISTINCT family_code AS c FROM product_application",
        "SELECT DISTINCT fastener_code AS c FROM system_matrix",
        "SELECT DISTINCT component_code AS c FROM system_matrix",
        "SELECT DISTINCT old_code AS c FROM supersession",
        "SELECT DISTINCT new_code AS c FROM supersession",
    ):
        for r in _q(sql):
            if r["c"]:
                ci.add(r["c"])
    return ci


def code_on_any_page(code_key: str) -> bool:
    """Is this canonical code mentioned anywhere in the indexed pages (excluding nothing)?"""
    rows = _q("SELECT 1 FROM pages WHERE ' ' || codes || ' ' LIKE ? LIMIT 1", (f"% {code_key} %",))
    return bool(rows)


def family_validated(family_key: str) -> bool:
    """True if the family's product range parsed and every row passed validators."""
    rows = _q(
        "SELECT COUNT(*) n, SUM(CASE WHEN valid=1 THEN 1 ELSE 0 END) ok FROM product_range WHERE family_key=?",
        (family_key,),
    )
    return bool(rows) and rows[0]["n"] > 0 and rows[0]["n"] == rows[0]["ok"]


# ---------------- lookups ----------------


def range_rows(family_key: str) -> list[dict[str, Any]]:
    rows = _q(
        "SELECT * FROM product_range WHERE family_key=? AND valid=1 ORDER BY length_mm",
        (family_key,),
    )
    if not rows:
        rows = _q(
            "SELECT * FROM product_range WHERE (family_key=? OR family_key=?) AND valid=1 ORDER BY length_mm",
            (codes.strip_n(family_key), family_key + "N"),
        )
    if not rows:
        # "A / B" sheets file all rows under B's family ("SF-4,8×60" under SF-M-4,8, loop round 28): by code prefix
        rows = _q("SELECT * FROM product_range WHERE code_key LIKE ? AND valid=1 ORDER BY length_mm",
                  (family_key + "X%",))
        # name them by their own code ("SF-4,8×60" -> SF-4,8), not by the sheet's last title code
        return [dict(r) | {"family_code": re.split(r"\s*[×x]\s*\d", r["product_code"])[0], "family_key": family_key}
                for r in rows]
    # and B's family then also holds A's rows ("IR2-M-4,8" listed the loose IR2-4,8×300): keep B's own codes
    own = [r for r in rows if (r["code_key"] or "").startswith(family_key + "X")]
    if own and len(own) < len(rows) and _title_pair(rows[0]["doc_id"]):
        rows = own
    return [dict(r) for r in rows]


@lru_cache(maxsize=256)
def _title_pair(doc_id: str) -> bool:
    r = _q("SELECT title FROM docs WHERE doc_id=?", (doc_id,))
    return bool(r) and "/" in re.sub(r"^Product Sheet\s+", "", r[0]["title"] or "").replace("IF/IG", "").replace("C/W", "")


def product_rows(code_key: str) -> list[dict[str, Any]]:
    rows = _q("SELECT * FROM product_range WHERE code_key IN (?, ?) AND valid=1", (code_key, codes.strip_n(code_key)))
    return [dict(r) for r in rows]


def by_material_no(no: str) -> list[dict[str, Any]]:
    out = [dict(r) | {"_table": "product_range"} for r in _q("SELECT * FROM product_range WHERE material_no=? AND valid=1", (no,))]
    out += [dict(r) | {"_table": "cat_article"} for r in _q("SELECT * FROM cat_article WHERE art_no=?", (no,))]
    return out


def application_rows(family_key: str) -> list[dict[str, Any]]:
    return [dict(r) for r in _q("SELECT * FROM product_application WHERE family_key=?", (family_key,))]


def matrix_rows(*, substrate: str | None = None, fastener_key: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM system_matrix WHERE recommended=1"
    args: list[Any] = []
    if substrate:
        sql += " AND lower(substrate) LIKE ?"
        args.append(f"%{substrate.lower()}%")
    if fastener_key:
        sql += " AND fastener_key=?"
        args.append(fastener_key)
    return [dict(r) for r in _q(sql, tuple(args))]


def supersession_for(code_key: str) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in _q(
            "SELECT * FROM supersession WHERE old_key IN (?, ?) ORDER BY effective_date DESC",
            (code_key, codes.strip_n(code_key)),
        )
    ]


@lru_cache(maxsize=1)
def _supersession_all() -> tuple[dict[str, Any], ...]:
    return tuple(dict(r) for r in _q("SELECT * FROM supersession ORDER BY effective_date DESC"))


def supersession_all() -> list[dict[str, Any]]:
    """Every supersession row (97 rows; cached). Used to match old names that are not resolvable codes."""
    return [dict(r) for r in _supersession_all()]


def selection_rows(substrate_word: str | None, cl_mm: int, family_hint: str | None = None) -> list[dict[str, Any]]:
    """Catalogue selection rows with the smallest cl_max >= cl_mm per table (page)."""
    sql = "SELECT * FROM cat_selection WHERE cl_max_mm >= ?"
    args: list[Any] = [cl_mm]
    if substrate_word:
        sql += " AND lower(substrate) LIKE ?"
        args.append(f"%{substrate_word.lower()}%")
    if family_hint:
        sql += " AND (replace(replace(upper(fastener_code),'-',''),' ','') LIKE ? OR upper(fastener_family) LIKE ?)"
        args += [f"%{family_hint}%", f"%{family_hint}%"]
    sql += " ORDER BY page, cl_max_mm"
    best: dict[tuple[Any, ...], dict[str, Any]] = {}
    for r in _q(sql, tuple(args)):
        d = dict(r)
        k = (d["page"], d.get("variant"))
        if k not in best:
            best[k] = d
    return list(best.values())


def hardboard_rows(board: str) -> list[dict[str, Any]]:
    return [dict(r) for r in _q("SELECT * FROM hardboard_predrill WHERE lower(board) LIKE ?", (f"%{board.lower()}%",))]


def pullthrough_rows(membrane_type: str | None = None, name_like: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM isoweld_pullthrough WHERE 1=1"
    args: list[Any] = []
    if membrane_type:
        sql += " AND lower(type) LIKE ?"
        args.append(f"%{membrane_type.lower()}%")
    if name_like:
        sql += " AND lower(name) LIKE ?"
        args.append(f"%{name_like.lower()}%")
    return [dict(r) for r in _q(sql, tuple(args))]
