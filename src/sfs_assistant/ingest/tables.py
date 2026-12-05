"""Structured fact tables from the SFS corpus -> SQLite (SETTINGS.db_path).

Run: `uv run python -m src.sfs_assistant.ingest.tables`

Parsers (one function each) read the documents with PyMuPDF `page.find_tables()` and write ONLY these tables:
product_range, product_application, combine_with, system_matrix, cat_article, cat_selection,
hardboard_predrill, isoweld_pullthrough, dop, warranty (+ their validation_log rows).

Generic table repairs (all layout-driven, no product facts in code):
* merged cells come back as None -> filled down from the row above ('' stays empty);
* tables whose detected right edge stops short of the text clip the last column ("1234567" -> "123456");
  `repair_right` re-reads every row band from `page.get_text("words")` up to the page width, replaces clipped
  tokens with the full word and appends words beyond the edge as an extra column;
* header cells that merge several labels ("PU Material no.") are split by a label vocabulary; the data cell's
  tokens are distributed over the labels;
* stacked cells ("A\\nB" with two material numbers) become one row per line.

Every row carries doc_id (ids.doc_id_for) + printed page + pdf page.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf

from ..config import SETTINGS
from ..core import codes
from . import schema
from .ids import doc_id_for, rel_path
from .validate import (
    Log,
    cross_check,
    summary,
    validate_cat_article,
    validate_cat_selection,
    validate_product_range,
)

MATNO_FULL = re.compile(r"\d{6,7}")

MY_TABLES = (
    "product_range",
    "product_application",
    "combine_with",
    "system_matrix",
    "cat_article",
    "cat_selection",
    "hardboard_predrill",
    "isoweld_pullthrough",
    "dop",
    "warranty",
)

# ================================================================= pure helpers (unit-tested)


def fill_down(rows: list[list[Any]]) -> list[list[Any]]:
    """Replace None (merged cell) with the value above in the same column; '' (truly empty) stays."""
    out: list[list[Any]] = []
    prev: list[Any] = []
    for r in rows:
        new = []
        for j, v in enumerate(r):
            if v is None and j < len(prev):
                v = prev[j]
            new.append(v)
        out.append(new)
        prev = new
    return out


def fill_right(row: list[Any]) -> list[Any]:
    out, last = [], None
    for v in row:
        if v is None or v == "":
            v = last
        out.append(v)
        last = v
    return out


_THOUSANDS = re.compile(r"\d{1,3}(?:[.,'    ]\d{3})+")


def parse_int(s: Any) -> int | None:
    """Pack units / CL values: '2.000' -> 2000, '1 000' -> 1000, '250' -> 250, '10/100' -> None (ambiguous)."""
    if s is None:
        return None
    if isinstance(s, int):
        return s
    t = str(s).strip().rstrip("*").strip()
    if not t:
        return None
    if re.fullmatch(r"\d+", t):
        return int(t)
    if _THOUSANDS.fullmatch(t):
        return int(re.sub(r"\D", "", t))
    return None


def parse_num(s: Any) -> float | None:
    """'75' -> 75.0, '0,6' -> 0.6, '–' -> None."""
    if s is None:
        return None
    t = str(s).strip().rstrip("*").strip().replace(",", ".")
    m = re.fullmatch(r"\d+(?:\.\d+)?", t)
    return float(t) if m else None


def first_int(s: Any) -> int | None:
    m = re.search(r"\d+", str(s or ""))
    return int(m.group(0)) if m else None


def norm(s: Any) -> str:
    t = str(s or "").replace("\n", " ").replace("­", "").replace("×", "x").lower()
    return re.sub(r"\s+", " ", t).strip()


def clean_cell(s: Any) -> str:
    return re.sub(r"[ \t]+", " ", str(s or "").replace("­", "")).strip()


def join_lines(lines: list[str]) -> str:
    """Join wrapped description lines, removing soft hyphenation 'sur- faces' -> 'surfaces'."""
    out = ""
    for ln in (x.strip() for x in lines):
        if not ln:
            continue
        out = out[:-1] + ln if out.endswith("-") and ln[:1].islower() else (out + " " + ln).strip()
    return re.sub(r"\s+", " ", out)


# header label vocabulary -> role (EN product sheets, DE + IT catalogues)
_ROLE_RX: list[tuple[str, re.Pattern]] = [
    ("code", re.compile(r"product code|bezeichnu|codice prodotto")),
    ("desc", re.compile(r"description|beschreibung|descrizione|anwendungshinweis")),
    ("colour", re.compile(r"colou?r")),
    ("head", re.compile(r"head drive")),
    ("sleeve_len", re.compile(r"sleeve length")),
    ("fastener_len", re.compile(r"fastener length")),
    ("wl", re.compile(r"(?:^|\s)wl(?:\s|$)")),
    ("tl", re.compile(r"(?:^|\s)tl(?:\s|$)|gewindelänge")),
    ("l", re.compile(r"^l(?:\s|$)|länge l")),
    ("pu", re.compile(r"(?:^|\s)pu(?:\s|$)|vpe|q\.tà")),
    ("mat", re.compile(r"material no|material n$|mat\. ?no|(?:^|\s)mat(?:\s|$)|art\.?-?nr|nr\. material|^no\.?$")),
]
_CL_RX = re.compile(r"(?:^|\s|\[)cl(?:\s|\[|$)|klemml|clamping length|serraggio")


def header_roles(h: Any) -> list[str]:
    """Roles named in one header cell, in reading order ('PU Material no.' -> ['pu', 'mat'])."""
    t = norm(h)
    if not t:
        return []
    found: list[tuple[int, str]] = []
    for role, rx in _ROLE_RX:
        m = rx.search(t)
        if m:
            found.append((m.start(), role))
    if _CL_RX.search(t):
        for word, role in (("min", "cl_min"), ("max", "cl_max")):
            i = t.find(word)
            if i >= 0:
                found.append((i, role))
        if not any(r in ("cl_min", "cl_max") for _, r in found):
            found.append((_CL_RX.search(t).start(), "cl"))
    if any(r == "code" for _, r in found):
        return ["code"]
    found.sort()
    roles: list[str] = []
    for _, r in found:
        if r not in roles:
            roles.append(r)
    return roles


def column_roles(header: list[Any]) -> list[list[str]]:
    """Per-column roles. A merged header cell followed by k None cells with k+1 labels spreads one label per column."""
    out: list[list[str]] = [header_roles(h) if h is not None else [] for h in header]
    j = 0
    while j < len(header):
        k = 0
        while j + 1 + k < len(header) and header[j + 1 + k] is None:
            k += 1
        if k and len(out[j]) == k + 1:
            labels = out[j]
            for i in range(k + 1):
                out[j + i] = [labels[i]]
        j += 1 + k
    return out


def row_record(cells: list[Any], roles: list[list[str]]) -> dict[str, str]:
    """Map one data row onto roles; a multi-role cell has its whitespace tokens distributed left to right."""
    rec: dict[str, str] = {}
    for v, rs in zip(cells, roles, strict=False):
        if not rs or v is None:
            continue
        s = str(v).strip()
        if len(rs) == 1:
            if s and rs[0] not in rec:
                rec[rs[0]] = s
            continue
        toks = s.split()
        for r, tok in zip(rs, toks, strict=False):
            rec.setdefault(r, tok)
    return rec


# ================================================================= PDF table access


@dataclass
class Tbl:
    rows: list[list[Any]]
    bands: list[tuple[float, float]]
    bbox: tuple[float, float, float, float]
    repaired: bool = False
    clipped: bool = False  # words extended beyond the detected right edge


@dataclass
class PageCtx:
    page: Any
    pno: int  # 1-based
    words: list = field(default_factory=list)
    _tables: list[Tbl] | None = None

    @property
    def tables(self) -> list[Tbl]:
        if self._tables is None:
            self._tables = []
            for t in self.page.find_tables().tables:
                rows = t.extract()
                # row band = intersection of the row's cells (a merged cell's bbox spans several rows)
                bands = []
                for r in t.rows:
                    cs = [c for c in r.cells if c]
                    bands.append((max(c[1] for c in cs), min(c[3] for c in cs)) if cs else (r.bbox[1], r.bbox[3]))
                if len(bands) != len(rows):
                    bands = (bands + [(t.bbox[1], t.bbox[3])] * len(rows))[: len(rows)]
                self._tables.append(Tbl(rows, bands, tuple(t.bbox)))
        return self._tables

    def band_words(self, y0: float, y1: float, x0: float = 0.0) -> list:
        if not self.words:
            self.words = self.page.get_text("words")
        return sorted(
            (w for w in self.words if y0 - 0.5 <= (w[1] + w[3]) / 2 <= y1 + 0.5 and w[0] >= x0 - 1.0),
            key=lambda w: w[0],
        )


def repair_right(pc: PageCtx, t: Tbl) -> Tbl:
    """Fix tables whose detected right edge clips the last column (see module docstring)."""
    if t.repaired:
        return t
    tx0, tx1 = t.bbox[0], t.bbox[2]
    per_row: list[tuple[list, list]] = []
    any_hit = False
    for y0, y1 in t.bands:
        ws = [w for w in pc.band_words(y0, y1, tx0) if w[2] > tx1 + 1.5]
        strad = [w for w in ws if w[0] < tx1]
        beyond = [w for w in ws if w[0] >= tx1]
        any_hit |= bool(ws)
        per_row.append((strad, beyond))
    if not any_hit:
        t.repaired = True
        return t
    new_rows: list[list[Any]] = []
    need_extra = False
    for row, (strad, beyond) in zip(t.rows, per_row, strict=False):
        row = list(row)
        extra = [w[4] for w in beyond]
        for w in strad:
            word = w[4]
            done = False
            for j in range(len(row) - 1, -1, -1):
                cell = row[j]
                if cell is None or not str(cell).strip():
                    continue
                toks = str(cell).split()
                if toks and word.startswith(toks[-1]) and word != toks[-1]:
                    toks[-1] = word
                    row[j] = " ".join(toks)
                    done = True
                break
            if not done and not (row and any(word == tok for c in row if c for tok in str(c).split())):
                extra.insert(0, word)
        if extra:
            need_extra = True
        new_rows.append(row + [" ".join(extra)])
    if not need_extra:
        new_rows = [r[:-1] for r in new_rows]
    return Tbl(new_rows, t.bands, (t.bbox[0], t.bbox[1], pc.page.rect.width, t.bbox[3]), True, True)


def reread_matno(pc: PageCtx, t: Tbl, y0: float, y1: float, cell: str) -> tuple[str | None, str | None]:
    """Material no. from the text layer: rightmost 5-7 digit token of the full-width row band.

    Only used when the table was clipped at the right edge or the cell is not a full 6-7 digit number.
    Returns (number, note) with note None (unchanged) / 'repaired' (cell was a prefix or empty) / 'differs'."""
    if not (t.clipped or not MATNO_FULL.fullmatch(cell or "")):
        return cell, None
    bw = pc.band_words(y0, y1, t.bbox[0])
    last = bw[-1][4] if bw else ""
    if not re.fullmatch(r"\d{5,7}", last) or last == cell:
        return (cell or None), None
    if not cell or last.startswith(cell):
        return last, "repaired"
    return last, "differs"


def line_items(page) -> list[tuple[float, float, float, str]]:
    """(y0, x0, x1, text) per text line."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            txt = "".join(s["text"] for s in ln["spans"]).strip()
            if txt:
                out.append((ln["bbox"][1], ln["bbox"][0], ln["bbox"][2], txt))
    return out


def printed_page(page, pno: int) -> int:
    m = re.search(r"(?m)^\s*(\d{1,3})/(\d{1,3})\s*$", page.get_text())
    return int(m.group(1)) if m else pno


# ================================================================= product sheets

PS_HEADINGS = (
    "Application",
    "Product Range",
    "Sika Private Label Range",
    "Private Label Range",
    "Products to combine with",
    "Tools and Accessories",
    "Recommendations for Installation",
    "Features and Benefits",
    "Technical data",
    "Scope of delivery",
    "Description",
    "Material",
    "Approvals",
)


def headings(page, names=PS_HEADINGS) -> list[tuple[float, str]]:
    """(y, canonical heading) for heading lines; 'Product Range – <qualifier>' counts as 'Product Range'."""
    out = []
    for y, x0, _x1, txt in line_items(page):
        if x0 > 60:
            continue
        for n in names:
            if txt == n or txt.startswith(n + " –") or txt.startswith(n + " -"):
                out.append((y, n))
                break
    return sorted(out)


def section_of(heads: list[tuple[float, str]], y: float, carry: str | None) -> str | None:
    sec = carry
    for hy, name in heads:
        if hy < y:
            sec = name
    return sec


def sheet_family(doc) -> tuple[str, str | None]:
    """Family code from the page header 'Product Sheet <name> | Vx.yy' (page 1 first, else majority)."""
    names = []
    for p in doc:
        m = re.search(r"Product Sheet\s+(.*?)\s*\|\s*V\d", p.get_text())
        if m and m.group(1).strip():
            names.append(m.group(1).strip())
    if not names:
        return "", None
    p1 = re.search(r"Product Sheet\s+(.*?)\s*\|\s*V\d", doc[0].get_text())
    full = p1.group(1).strip() if p1 and p1.group(1).strip() else Counter(names).most_common(1)[0][0]
    toks = full.split()
    code_toks = [t for t in toks if re.search(r"\d", t)]
    fam = code_toks[-1] if code_toks else full
    brand = " ".join(toks[: toks.index(fam)]) if fam in toks and toks.index(fam) > 0 else None
    return fam, brand


def _title_codes(doc) -> list[str]:
    """All product codes of a page-1 title 'Product Sheet A / B | V3.01' (in order; the last one is sheet_family's)."""
    m = re.search(r"Product Sheet\s+(.*?)\s*\|\s*V\d", doc[0].get_text())
    if not m:
        return []
    return [t for part in m.group(1).split("/") for t in part.split() if re.search(r"\d", t)]


def code_hits(page, bbox) -> int:
    txt = page.get_text(clip=pymupdf.Rect(bbox))
    return len(re.findall(r"(?<![\w])[A-Za-z][\w,.\-/¼\"]*?[×x]\d{2,4}(?!\d)", txt))


def _split_stacked(rec: dict[str, str]) -> list[dict[str, str]]:
    code_lines = [x for x in rec.get("code", "").split("\n") if x.strip()]
    mat_lines = [x for x in rec.get("mat", "").split("\n") if x.strip()]
    if len(code_lines) > 1 and len(mat_lines) == len(code_lines):
        n = len(code_lines)
        outs = []
        for i in range(n):
            r2 = {}
            for k, v in rec.items():
                ls = [x for x in v.split("\n") if x.strip()]
                r2[k] = ls[i] if len(ls) == n else v
            outs.append(r2)
        return outs
    return [rec]


def range_rows_from_table(
    pc: PageCtx,
    t: Tbl,
    *,
    family_code: str,
    doc_id: str,
    page: int,
    table_id: str,
    brand: str | None,
    section: str | None,
    log: Log,
) -> tuple[list[dict], dict | None]:
    """Product-range style table (code ... PU, material no.) -> product_range rows."""
    t = repair_right(pc, t)
    hdr_idx = next((i for i, r in enumerate(t.rows[:2]) if r and "code" in header_roles(r[0])), None)
    if hdr_idx is None:
        return [], None
    roles = column_roles(t.rows[hdr_idx])
    flat = {r for rs in roles for r in rs}
    if not ({"mat", "pu"} & flat):
        return [], None
    data = fill_down([list(r) for r in t.rows[hdr_idx + 1 :]])
    bands = t.bands[hdr_idx + 1 :]
    out: list[dict] = []
    for cells, (y0, y1) in zip(data, bands, strict=False):
        rec = row_record(cells, roles)
        if not rec.get("code") or header_roles(rec["code"]) == ["code"]:
            continue
        for sub in _split_stacked(rec):
            code_raw = clean_cell(sub["code"].replace("\n", " "))
            footnote = "*" if code_raw.endswith("*") else None
            code_disp = code_raw.rstrip("*").strip()
            mat = (sub.get("mat") or "").strip()
            reread = False
            if "\n" not in rec.get("mat", ""):
                new, note = reread_matno(pc, t, y0, y1, mat)
                if note:
                    log.add(
                        "product_range",
                        doc_id,
                        page,
                        "warn" if note == "differs" else "info",
                        "matno_reread" if note == "differs" else "matno_repaired",
                        f"{code_disp}: cell {mat!r} -> text layer {new!r}",
                    )
                reread = bool(new) and (t.clipped or not MATNO_FULL.fullmatch(mat))
                mat = new or mat
            pu_raw = sub.get("pu")
            pu = parse_int(pu_raw)
            extra = {k: v for k, v in sub.items() if k not in {"code", "mat", "pu", "l", "tl"} and v}
            if pu_raw and pu is None:
                extra["pu_raw"] = pu_raw
            if footnote:
                extra["footnote"] = footnote
            if brand:
                extra["brand"] = brand
            if section:
                extra["section"] = section
            ck = codes.key(code_disp)
            out.append(
                {
                    "family_code": family_code or code_disp,
                    "family_key": codes.key(family_code) if family_code else codes.split(ck)[0],
                    "product_code": code_disp,
                    "code_key": ck,
                    "length_mm": parse_num(sub.get("l")),
                    "tl_mm": parse_num(sub.get("tl")),
                    "d_mm": None,
                    "pu": pu,
                    "material_no": mat or None,
                    "extra": json.dumps(extra, ensure_ascii=False) if extra else None,
                    "doc_id": doc_id,
                    "page": page,
                    "page_pdf": pc.pno,
                    "valid": 1,
                    "issues": None,
                    "_table": table_id,
                    "_matno_reread": reread,
                }
            )
    meta = {"table": table_id, "doc_id": doc_id, "page": page, "expected": code_hits(pc.page, t.bbox)}
    return out, meta


def classify_partner(code: str, desc: str, section: str | None) -> str:
    if section == "Tools and Accessories":
        return "tool"
    if "+" in code:
        return "sleeve+stress plate"
    d = desc.lower()
    kws = [
        ("sleeve", "sleeve"),
        ("stress plate", "stress plate"),
        ("steel bar", "steel bar"),
        ("tube", "sleeve"),
        ("fastener", "fastener"),
        ("pad", "accessory"),
        ("rivet", "fastener"),
        ("bit", "tool"),
        ("drill", "tool"),
        ("drive bar", "tool"),
        ("adapter", "tool"),
        ("tool", "tool"),
        ("socket", "tool"),
    ]
    best = None
    for kw, typ in kws:
        m = re.search(rf"\b{re.escape(kw)}s?\b", d)  # whole words: 'self-drilling' is not a drill
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), typ)
    return best[1] if best else "other"


def combine_rows_from_table(t: Tbl, *, family_code: str, doc_id: str, page: int, pno: int, section: str) -> list[dict]:
    """'Products to combine with' / 'Tools and Accessories' table -> combine_with rows.

    A non-empty code cell starts a new entry unless the running description has not finished its sentence and the
    row's text continues it in lower case (two codes sharing one description)."""
    if not t.rows or norm(t.rows[0][0]) not in ("product code",):
        return []
    entries: list[dict] = []
    for r in t.rows[1:]:
        code = clean_cell(r[0]) if r and r[0] else ""
        desc = clean_cell(" ".join(clean_cell(c) for c in r[1:] if c)) if len(r) > 1 else ""
        if code:
            cont = entries and not entries[-1]["lines"][-1].rstrip().endswith(".") and desc[:1].islower()
            if cont:
                entries[-1]["codes"] += [c for c in code.split("\n") if c.strip()]
                entries[-1]["lines"].append(desc)
            else:
                entries.append({"codes": [c.strip() for c in code.split("\n") if c.strip()], "lines": [desc]})
        elif entries and desc:
            entries[-1]["lines"].append(desc)
    out = []
    for e in entries:
        desc = join_lines([x for ln in e["lines"] for x in ln.split("\n")])
        for c in e["codes"]:
            c = c.strip().rstrip("*")
            out.append(
                {
                    "family_code": family_code,
                    "family_key": codes.key(family_code),
                    "partner_code": c,
                    "partner_key": codes.key(c),
                    "partner_type": classify_partner(c, desc, section),
                    "description": desc,
                    "doc_id": doc_id,
                    "page": page,
                    "page_pdf": pno,
                }
            )
    return out


def _application_from_table(rows: list[list[Any]]) -> list[tuple[str, list[str]]]:
    """[(label, [value per substrate column])] from a find_tables Application table (first row = Substrate)."""
    out: list[tuple[str, list[str]]] = []
    for r in rows:
        label = clean_cell(r[0]) if r[0] else ""
        vals = [clean_cell(v) if v else "" for v in r[1:]]
        out.append((label, vals))
    return out


def _application_from_words(pc: PageCtx) -> list[tuple[str, list[str]]]:
    """Fallback when find_tables misses the p1 Application table: rebuild it from word positions.
    Columns are anchored on the 'Substrate' row; value words are clustered by x-gaps and assigned to the
    overlapping (else nearest) column, because the last column is right-aligned."""
    words = pc.page.get_text("words")
    app = [w for w in words if w[4] == "Application" and w[0] < 60]
    if not app:
        return []
    y_app = app[0][3]
    subs = [w for w in words if w[4] == "Substrate" and w[0] < 60 and w[1] > y_app]
    if not subs:
        return []
    y_first = subs[0][1]
    # group words into lines by y
    lines: dict[int, list] = {}
    for w in words:
        if w[1] >= y_first - 1 and w[1] < y_first + 200:
            lines.setdefault(round(w[1]), []).append(w)
    ys = sorted(lines)
    out: list[tuple[str, list[str]]] = []
    cols: list[tuple[float, float]] = []
    label_x1 = None
    prev_y = None
    for y in ys:
        ws = sorted(lines[y], key=lambda w: w[0])
        if prev_y is not None and y - prev_y > 22:
            break
        prev_y = y
        groups: list[list] = []
        for w in ws:
            if groups and w[0] - groups[-1][-1][2] < 8:
                groups[-1].append(w)
            else:
                groups.append([w])
        if not cols:  # Substrate row: first group is the label, the rest are the column headers
            label_x1 = groups[0][-1][2]
            cols = [(g[0][0], g[-1][2]) for g in groups[1:]]
            out.append(("Substrate", [" ".join(w[4] for w in g) for g in groups[1:]]))
            continue
        label_ws = [g for g in groups if g[0][0] < 60]
        label = " ".join(w[4] for g in label_ws for w in g)
        if label in PS_HEADINGS or (label and label_x1 and any(w[0] > 300 for g in label_ws for w in g)):
            break
        vals = [""] * len(cols)
        for g in groups:
            if g in label_ws:
                continue
            gx0, gx1 = g[0][0], g[-1][2]
            ov = [max(0.0, min(gx1, cx1) - max(gx0, cx0)) for cx0, cx1 in cols]
            j = (
                max(range(len(cols)), key=lambda i: ov[i])
                if max(ov) > 0
                else min(range(len(cols)), key=lambda i: abs((gx0 + gx1) / 2 - (cols[i][0] + cols[i][1]) / 2))
            )
            vals[j] = (vals[j] + " " + " ".join(w[4] for w in g)).strip()
        if not label and not any(vals):
            continue
        out.append((label, vals))
    return out


def application_rows(pc: PageCtx, *, family_code: str, doc_id: str, page: int) -> list[dict]:
    grid: list[tuple[str, list[str]]] = []
    for t in pc.tables:
        if t.rows and norm(t.rows[0][0]) == "substrate":
            grid = _application_from_table(t.rows)
            break
    if not grid and "Application" in pc.page.get_text():
        grid = _application_from_words(pc)
    if not grid or grid[0][0] != "Substrate":
        return []
    substrates = grid[0][1]
    merged: list[tuple[str, list[str]]] = []
    for label, vals in grid[1:]:
        if not label and merged:  # continuation line of the previous label
            prev = merged[-1][1]
            merged[-1] = (
                merged[-1][0],
                [(a + "; " + b).strip("; ") if b else a for a, b in zip(prev, vals, strict=False)],
            )
        else:
            merged.append((label, vals))
    out = []
    for j, sub in enumerate(substrates):
        if not sub:
            continue
        rec: dict[str, Any] = {"quality": None, "thickness": None, "setting_depth": None}
        extra: dict[str, str] = {}
        for label, vals in merged:
            v = vals[j] if j < len(vals) else ""
            lab = label.lower()
            if lab.startswith("substrate quality"):
                rec["quality"] = v or None
            elif lab.startswith("substrate thickness"):
                rec["thickness"] = v or None
            elif lab.startswith("setting depth"):
                rec["setting_depth"] = v or None
            elif v:
                extra[label] = v
        out.append(
            {
                "family_code": family_code,
                "family_key": codes.key(family_code),
                "substrate": sub,
                **rec,
                "extra": json.dumps(extra, ensure_ascii=False) if extra else None,
                "doc_id": doc_id,
                "page": page,
                "page_pdf": pc.pno,
            }
        )
    return out


def parse_product_sheets(log: Log) -> dict[str, list]:
    root = SETTINGS.data_dir / "Product Sheets"
    res: dict[str, list] = {"product_range": [], "product_application": [], "combine_with": [], "_meta": []}
    for path in sorted(root.rglob("*.pdf")):
        if "System" in path.parent.name and "Overview" in path.parent.name:
            continue
        doc_id = doc_id_for(path)
        doc = pymupdf.open(path)
        fam, brand = sheet_family(doc)
        is_tools = "Tools" in path.parent.name
        carry: str | None = None
        tool_fam: str | None = None
        n_range = 0
        for i, page in enumerate(doc):
            pc = PageCtx(page, i + 1)
            pg = printed_page(page, i + 1)
            heads = headings(page)
            if is_tools:
                # a tool page has the tool title on the line right before the 'Application' heading
                lines = [ln.strip() for ln in page.get_text().splitlines() if ln.strip()]
                if "Application" in lines:
                    k = lines.index("Application")
                    if k > 0 and lines[k - 1]:
                        tool_fam = lines[k - 1].split()[0]
                acc = re.search(r"Accessories for (\S+)", page.get_text())
                if acc:
                    tool_fam = acc.group(1)
            if i == 0 and not is_tools:
                res["product_application"] += application_rows(pc, family_code=fam, doc_id=doc_id, page=pg)
            for ti, t in enumerate(pc.tables):
                sec = section_of(heads, t.bbox[1], carry)
                h0 = norm(t.rows[0][0]) if t.rows and t.rows[0] else ""
                # range tables are recognised by their header roles (code + PU/material no.), not by heading
                if is_tools or sec not in ("Products to combine with", "Tools and Accessories", "Application"):
                    f = fam
                    if is_tools:
                        f = tool_fam or ""
                    rows, meta = range_rows_from_table(
                        pc,
                        t,
                        family_code=f,
                        doc_id=doc_id,
                        page=pg,
                        table_id=f"{doc_id}:{i + 1}:{ti}",
                        brand=brand,
                        section=sec,
                        log=log,
                    )
                    if rows:
                        n_range += len(rows)
                        res["product_range"] += rows
                        res["_meta"].append(meta)
                        continue
                if (
                    not is_tools
                    and sec in ("Products to combine with", "Tools and Accessories")
                    and h0 == "product code"
                ):
                    res["combine_with"] += combine_rows_from_table(
                        t, family_code=fam, doc_id=doc_id, page=pg, pno=i + 1, section=sec
                    )
            if heads:
                carry = heads[-1][1]
        # "Product Sheet IR2-4,8 / IR2-M-4,8": application and combination tables apply to every code in the title,
        # not only the last one (IR2-4,8's substrate minimums were missing, loop round 27)
        for tbl in ("product_application", "combine_with"):
            mine = [r for r in res[tbl] if r["doc_id"] == doc_id and r["family_code"] == fam]
            for other in _title_codes(doc)[:-1]:
                if other != fam:
                    res[tbl] += [{**r, "family_code": other, "family_key": codes.key(other)} for r in mine]
        if n_range == 0:
            log.add("product_range", doc_id, None, "error", "no_range_table", f"{path.name}: no product range parsed")
        if (
            not is_tools
            and "Fasteners" in path.parent.name
            and not any(r["doc_id"] == doc_id for r in res["product_application"])
        ):
            log.add("product_application", doc_id, 1, "warn", "no_application", f"{path.name}: no application table")
    return res


# ================================================================= system & product overview


def parse_system_matrix(log: Log) -> list[dict]:
    """System & Product Overview -> one row per (fastener, component) cell.

    Decoding of the single-page matrix returned by find_tables:
    * Header rows 0–2 are merged horizontally (None to the right): row 0 = fastening system (brand name),
      row 1 = system type (full metallic / sleeve system), row 2 = component kind (stress plate / sleeve /
      sleeve + stress plate). They are filled to the right.
    * Header row 3 holds the component code of each column followed by a footnote marker 'n)'. The legend
      under the matrix gives each marker's meaning (membrane and insulation / insulation only / membrane only);
      `footnote` stores "n: <meaning>".
    * Columns 0–2 of the body: substrate, fastener material, fastener code; 0 and 1 are merged downwards (None)
      and filled down. A fastener cell 'A/B' names two fasteners (loose and magazined) when every part contains
      a digit; component codes containing '/' (e.g. a two-letter brand pair) are single codes.
    * Body cell '•' = recommended combination -> recommended=1; empty -> 0 (row kept so 'not recommended' can
      be answered). Component combos 'X + Y' are kept as one component_code.
    """
    paths = list((SETTINGS.data_dir / "Product Sheets").glob("01*/*.pdf"))
    out: list[dict] = []
    for path in paths:
        doc_id = doc_id_for(path)
        page = pymupdf.open(path)[0]
        tabs = page.find_tables().tables
        if not tabs:
            log.add("system_matrix", doc_id, 1, "error", "no_table", "matrix not found")
            continue
        rows = tabs[0].extract()
        legend = dict(re.findall(r"(?m)^\s*(\d)\)\s*(.+?)\s*$", page.get_text()))
        hdr = [fill_right(rows[k]) for k in range(3)]
        comp_row = rows[3]
        body = fill_down([list(r) for r in rows[4:]])
        for r in body:
            substrate, material, fast = (clean_cell(x).replace("\n", " ") for x in r[:3])
            parts = [p.strip() for p in fast.split("/")]
            fasteners = parts if len(parts) > 1 and all(re.search(r"\d", p) for p in parts) else [fast]
            for j in range(3, len(r)):
                comp_raw = clean_cell(comp_row[j]).replace("\n", " ")
                m = re.match(r"(.*?)\s*(\d)\)\s*$", comp_raw)
                comp, fn = (m.group(1).strip(), m.group(2)) if m else (comp_raw, None)
                system = clean_cell(hdr[0][j]).split("\n")[0].replace("®", "").strip()
                kind = f"{clean_cell(hdr[1][j])} / {clean_cell(hdr[2][j])}"
                val = clean_cell(r[j])
                for fcode in fasteners:
                    out.append(
                        {
                            "substrate": substrate,
                            "fastener_material": material,
                            "fastener_code": fcode,
                            "fastener_key": codes.key(fcode),
                            "system": system,
                            "kind": kind,
                            "component_code": comp,
                            "component_key": codes.key(comp),
                            "footnote": f"{fn}: {legend[fn]}" if fn and fn in legend else fn,
                            "recommended": 1 if "•" in val else 0,
                            "doc_id": doc_id,
                            "page": 1,
                            "page_pdf": 1,
                        }
                    )
                if val and "•" not in val:
                    log.add("system_matrix", doc_id, 1, "warn", "cell_value", f"unexpected cell {val!r}")
    return out


# ================================================================= catalogues

SEL_BLOCK = "befestigungsuntergrund"


def _block_values(pc: PageCtx, t: Tbl) -> dict[str, str | None]:
    t = repair_right(pc, t)
    hdr = [norm(h) for h in t.rows[0]]
    vals = t.rows[1] if len(t.rows) > 1 else []

    def get(prefix: str) -> str | None:
        for h, v in zip(hdr, vals, strict=False):
            if h.startswith(prefix):
                parts = [p.strip().rstrip(",").strip() for p in str(v or "").split("\n") if p.strip()]
                s = ", ".join(parts)
                return None if s in ("", "–", "-") else s
        return None

    return {
        "substrate": get("befestigungsunter"),
        "fastener_family": get("befestiger"),
        "stress_plate": get("lastverteil"),
        "sleeve_family": get("tülle"),
        "variant": get("aus"),
    }


def _title_above(pc: PageCtx, y: float, carry: str | None) -> str | None:
    best = carry
    for ly, _x0, _x1, txt in sorted(line_items(pc.page)):
        if ly < y and txt.startswith("Auswahl"):
            best = txt
    return best


def _article_rows(pc: PageCtx, t: Tbl, *, catalogue: str, doc_id: str) -> list[dict]:
    t = repair_right(pc, t)
    hdr_idx = next((i for i, r in enumerate(t.rows[:2]) if r and "code" in header_roles(r[0])), None)
    if hdr_idx is None:
        return []
    roles = column_roles(t.rows[hdr_idx])
    flat = {r for rs in roles for r in rs}
    if "mat" not in flat or len(roles) > 8:
        return []
    out = []
    data = fill_down([list(r) for r in t.rows[hdr_idx + 1 :]])
    for cells, (y0, y1) in zip(data, t.bands[hdr_idx + 1 :], strict=False):
        rec = row_record(cells, roles)
        if not rec.get("code") or header_roles(rec["code"]) == ["code"]:
            continue
        for sub in _split_stacked(rec):
            code = clean_cell(sub["code"].replace("\n", " ")).rstrip("*").strip()
            art = (sub.get("mat") or "").strip()
            if "\n" not in rec.get("mat", ""):
                new, _note = reread_matno(pc, t, y0, y1, art)
                art = new or art
            ck = codes.key(code)
            out.append(
                {
                    "catalogue": catalogue,
                    "product_code": code,
                    "code_key": ck,
                    "family_key": codes.split(ck)[0],
                    "length_mm": parse_num(sub.get("l")),
                    "pu": parse_int(sub.get("pu")),
                    "art_no": art or None,
                    "description": join_lines(str(sub.get("desc") or "").split("\n")) or None,
                    "doc_id": doc_id,
                    "page": pc.pno,
                    "page_pdf": pc.pno,
                }
            )
    return out


def _selection_rows(
    pc: PageCtx, t: Tbl, block: dict, *, title: str | None, seq: str, catalogue: str, doc_id: str, log: Log
) -> list[dict] | None:
    """CL selection table -> cat_selection rows; None if the table is not a selection table.

    Layouts (dispatched on header text):
    * two header rows, groups 'Tülle' + 'Befestiger': one row with sleeve_* and fastener_* columns;
    * two header rows, groups 'Befestiger <material A>' + 'Befestiger <material B>': two rows per CL value,
      variant gets the material; no sleeve;
    * one header row (CL max [, CL min], Bezeichnung, VPE, Art.-Nr.): fastener (+ plate from the header block) or
      a pre-assembled set 'SLEEVE/FASTENER'. For a set, fastener_code holds the full set code and fastener_pu /
      fastener_art the set's PU / article no.; sleeve_code holds the sleeve part (for lookups), sleeve_art is NULL.
      The schema has no cl_min column: a CL min is appended to `variant` as 'CL min N mm'.
    """
    t = repair_right(pc, t)
    h0 = [norm(x) for x in t.rows[0]]
    if not h0 or not h0[0]:
        return None
    base = {
        "catalogue": catalogue,
        "system_header": title,
        **block,
        "doc_id": doc_id,
        "page": pc.pno,
        "page_pdf": pc.pno,
        "_seq": seq,
    }
    out: list[dict] = []
    two_row = h0[0].startswith("cl") and len(t.rows) > 1 and "bezeichnung" in [norm(x) for x in t.rows[1]]
    if two_row:
        groups = fill_right([clean_cell(x) if x else None for x in t.rows[0]])
        subs = [norm(x) for x in t.rows[1]]
        cols: dict[str, dict[str, int]] = {}
        for j in range(1, len(subs)):
            g = groups[j] or ""
            role = {"bezeichnung": "code", "vpe [st.]": "pu"}.get(subs[j], "art" if "art" in subs[j] else None)
            if role:
                cols.setdefault(g, {})[role] = j
        gnames = list(cols)
        is_sleeve_pair = any(norm(g).startswith("tülle") for g in gnames)
        for ri, r in enumerate(t.rows[2:]):
            cl = first_int(r[0])
            if cl is None and not any(clean_cell(x) for x in r[1:]):
                continue
            src = (seq, pc.pno, ri)

            def triple(g, r=r):
                c = cols[g]
                code = clean_cell(r[c["code"]]) if c.get("code") is not None and r[c["code"]] else None
                return (
                    code,
                    parse_int(r[c["pu"]]) if "pu" in c else None,
                    clean_cell(r[c["art"]]) if "art" in c and r[c["art"]] else None,
                )

            if is_sleeve_pair:
                sg = next(g for g in gnames if norm(g).startswith("tülle"))
                fg = next((g for g in gnames if g != sg), None)
                s_code, s_pu, s_art = triple(sg)
                f_code, f_pu, f_art = triple(fg) if fg else (None, None, None)
                out.append(
                    {
                        **base,
                        "cl_max_mm": cl,
                        "sleeve_code": s_code,
                        "sleeve_pu": s_pu,
                        "sleeve_art": s_art,
                        "fastener_code": f_code,
                        "fastener_pu": f_pu,
                        "fastener_art": f_art,
                        "_src": src,
                    }
                )
            else:
                for g in gnames:
                    f_code, f_pu, f_art = triple(g)
                    if not f_code:
                        continue
                    mat = re.sub(r"(?i)^befestiger\s*", "", g).strip()
                    variant = "; ".join(x for x in (block.get("variant"), mat) if x)
                    out.append(
                        {
                            **base,
                            "variant": variant,
                            "cl_max_mm": cl,
                            "sleeve_code": None,
                            "sleeve_pu": None,
                            "sleeve_art": None,
                            "fastener_code": f_code,
                            "fastener_pu": f_pu,
                            "fastener_art": f_art,
                            "_src": src,
                        }
                    )
        return out
    roles = column_roles(t.rows[0])
    flat = [r for rs in roles for r in rs]
    if "code" not in flat or "cl_max" not in flat or len(roles) > 8:
        return None
    # one header row; header cells may be 'CL [mm] max.' -> cl_max, 'Min. Klemmlänge' -> cl_min
    data = fill_down([list(r) for r in t.rows[1:]])
    for ri, cells in enumerate(data):
        rec = row_record(cells, roles)
        cl = first_int(rec.get("cl_max"))
        code = clean_cell(rec.get("code"))
        if not code or header_roles(code) == ["code"]:
            continue
        variant = block.get("variant")
        if rec.get("cl_min"):
            variant = "; ".join(x for x in (variant, f"CL min {first_int(rec['cl_min'])} mm") if x)
        # sleeve part of a pre-assembled set: only when the header block names a sleeve and the part has a digit
        head = code.split("/")[0]
        sleeve_code = head if "/" in code and block.get("sleeve_family") and re.search(r"\d", head) else None
        out.append(
            {
                **base,
                "variant": variant,
                "cl_max_mm": cl,
                "sleeve_code": sleeve_code,
                "sleeve_pu": None,
                "sleeve_art": None,
                "fastener_code": code,
                "fastener_pu": parse_int(rec.get("pu")),
                "fastener_art": clean_cell(rec.get("mat")) or None,
                "_src": (seq, pc.pno, ri),
            }
        )
    return out


def merge_mislabelled_pairs(sels: list[dict], log: Log | None = None) -> list[dict]:
    """A loose sleeve + fastener table whose two column groups are headed "Befestiger Kohlenstoffstahl / Befestiger
    Edelstahl" holds the SLEEVE in the first group and the FASTENER in the second (loop round 32: "Befestiger
    FI-R-20×270n" was served). Detected by content: the carbon-steel row's code is of the block's sleeve family and
    the stainless row of the same block and CL is of its fastener family. Merged into one row with both codes."""
    def fam_of(code: str | None) -> str:
        return codes.key(re.split(r"[×x]\d", code or "")[0])

    by_key: dict[tuple, dict[str, dict]] = {}
    for r in sels:
        v = (r.get("variant") or "").lower()
        mat = "carbon" if "kohlenstoff" in v else "stainless" if "edelstahl" in v else None
        if mat and r.get("sleeve_family") and not r.get("sleeve_code"):
            k = (r["doc_id"], r["page"], r["fastener_family"], r["sleeve_family"], r["cl_max_mm"])
            by_key.setdefault(k, {})[mat] = r
    drop: set[int] = set()
    merged = []
    for k, pair in by_key.items():
        c, st = pair.get("carbon"), pair.get("stainless")
        if not (c and st):
            continue
        sleeve_ok = fam_of(c["fastener_code"]).startswith(codes.strip_n(codes.key(k[3]))[:4])
        if sleeve_ok and fam_of(st["fastener_code"]) == codes.key(k[2]):
            new = {**st, "sleeve_code": c["fastener_code"], "sleeve_pu": c.get("fastener_pu"),
                   "sleeve_art": c.get("fastener_art"),
                   "variant": re.sub(r";\s*(?:edelstahl|kohlenstoffstahl)", "", st.get("variant") or "", flags=re.I)}
            merged.append(new)
            drop |= {id(c), id(st)}
    if merged and log is not None:
        log.add("cat_selection", merged[0]["doc_id"], merged[0]["page"], "warn", "merged_mislabelled_pairs",
                f"{len(merged)} sleeve+fastener rows merged from mislabelled material columns")
    return [r for r in sels if id(r) not in drop] + merged


def parse_catalogue(path: Path, catalogue: str, log: Log, *, selection: bool) -> tuple[list[dict], list[dict]]:
    doc_id = doc_id_for(path)
    doc = pymupdf.open(path)
    arts: list[dict] = []
    sels: list[dict] = []
    block: dict | None = None
    block_no = 0
    title: str | None = None
    for i, page in enumerate(doc):
        txt = page.get_text()
        if not re.search(r"Art\.-Nr|Nr\. material|Mat\. No|Material No", txt):
            continue
        pc = PageCtx(page, i + 1)
        for t in pc.tables:
            if not t.rows or not t.rows[0]:
                continue
            h0 = norm(t.rows[0][0])
            if selection and h0.startswith(SEL_BLOCK):
                block = _block_values(pc, t)
                block_no += 1
                title = None
                continue
            if (
                selection
                and block is not None
                and (h0.startswith("cl") or "klemml" in " ".join(norm(x) for x in t.rows[0]))
            ):
                title = _title_above(pc, t.bbox[1], title)
                seq = f"{catalogue}:{block_no}:{title or ''}"
                rows = _selection_rows(pc, t, block, title=title, seq=seq, catalogue=catalogue, doc_id=doc_id, log=log)
                if rows is None:
                    log.add(
                        "cat_selection",
                        doc_id,
                        i + 1,
                        "info",
                        "layout_skipped",
                        f"selection-like table not parsed (header {t.rows[0][:3]!r})",
                    )
                else:
                    sels += rows
                continue
            if selection and len(t.rows[0]) > 8 and any("cl" in norm(x) for x in t.rows[0] if x):
                log.add(
                    "cat_selection",
                    doc_id,
                    i + 1,
                    "info",
                    "layout_skipped",
                    "matrix layout (fastener × sleeve CL ranges) not parsed",
                )
                continue
            arts += _article_rows(pc, t, catalogue=catalogue, doc_id=doc_id)
    return arts, sels


# ================================================================= hardboard / isoweld / dop / warranty


def load_hardboard(log: Log) -> list[dict]:
    """Hand-curated CSV (SETTINGS.derived_dir/curated/hardboard_predrill.csv; never in the repo).
    Columns: file, page, board, cover_mm, roof_mm, system, membrane, material, value, footnote."""
    p = SETTINGS.derived_dir / "curated" / "hardboard_predrill.csv"
    if not p.exists():
        log.add("hardboard_predrill", None, None, "error", "missing_csv", f"{p} not found; table left empty")
        return []
    out = []
    with p.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            path = SETTINGS.data_dir / r["file"]
            if not path.exists():
                log.add("hardboard_predrill", None, None, "error", "missing_file", r["file"])
                continue
            out.append(
                {
                    "board": r["board"],
                    "cover_mm": r["cover_mm"] or None,
                    "roof_mm": r["roof_mm"] or None,
                    "system": r["system"],
                    "membrane": r["membrane"] or None,
                    "material": r["material"] or None,
                    "value": r["value"],
                    "footnote": r["footnote"] or None,
                    "doc_id": doc_id_for(path),
                    "page": int(r["page"]),
                    "page_pdf": int(r["page"]),
                }
            )
    return out


def _mm(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip().lower()
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*mils?", s)
    if m:
        return round(float(m.group(1).replace(",", ".")) * 0.0254, 3)
    return parse_num(s)


def parse_isoweld(log: Log) -> list[dict]:
    import openpyxl

    path = SETTINGS.data_dir / "isoweld Pull-through Values" / "isoweld Pull-through Values.xlsx"
    doc_id = doc_id_for(path)
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["Values"]
    # correction factors: a header row naming the membrane types, next rows Cdyn / Cexc
    factors: dict[str, dict[str, float]] = {}
    for r in range(1, 8):
        row = [c.value for c in ws[r]]
        types = {j: v for j, v in enumerate(row) if isinstance(v, str) and v.strip() in ("PVC", "TPO", "EPDM")}
        if types:
            for rr in (r + 1, r + 2):
                vals = [c.value for c in ws[rr]]
                lab = str(vals[0] or "")
                name = "cdyn" if "Cdyn" in lab else "cexc" if "Cexc" in lab else None
                if name:
                    for j, ty in types.items():
                        factors.setdefault(ty.strip(), {})[name] = vals[j]
            break
    # data rows start after the '(mm)' unit row
    start = next(r for r in range(1, 20) if any(str(c.value or "").strip() == "(mm)" for c in ws[r])) + 1
    out = []
    for r in range(start, ws.max_row + 1):
        v = [c.value for c in ws[r]]
        if not v[0] or not v[1]:
            continue
        typ = str(v[0]).strip()
        extra = {
            "lab_order": v[4],
            "x_mean": v[5],
            "s": v[6],
            "k": v[7],
            "f5": v[8],
            "w_char": v[9],
            "gamma_m": v[10],
            **{k: x for k, x in factors.get(typ.split("/")[0], {}).items()},
        }
        thick = _mm(v[3])
        if thick is None:
            log.add("isoweld_pullthrough", doc_id, None, "warn", "thickness", f"row {r}: thickness {v[3]!r}")
        out.append(
            {
                "type": typ,
                "name": str(v[1]).strip(),
                "oem": (str(v[2]).strip() if v[2] else None),
                "thickness_mm": thick,
                "thickness_raw": None if v[3] is None else str(v[3]),
                "design_n": v[11] if isinstance(v[11], (int, float)) else None,
                "limited_n": v[12] if isinstance(v[12], (int, float)) else None,
                "comment": (str(v[13]).strip() if v[13] else None),
                "extra": json.dumps(extra, ensure_ascii=False, default=str),
                "doc_id": doc_id,
                "row_no": r,
            }
        )
        lim, com = v[12], str(v[13] or "")
        m = re.search(r"[Ll]imited to (\d+)\s*N", com)
        if m and isinstance(lim, (int, float)) and abs(float(m.group(1)) - lim) > 0.5:
            log.add(
                "isoweld_pullthrough",
                doc_id,
                None,
                "warn",
                "comment_conflict",
                f"row {r}: comment says {m.group(0)!r} but limited value is {lim}",
            )
    return out


def _iso_date(s: str) -> str | None:
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s)
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else None


def parse_dops(log: Log) -> list[dict]:
    out = []
    cat_map = {"fasteners": "fastener", "sleeves": "sleeve", "stress plates": "stress plate"}
    for path in sorted((SETTINGS.data_dir / "DoPs").rglob("*.pdf")):
        doc_id = doc_id_for(path)
        doc = pymupdf.open(path)
        langs: list[str] = []
        en_page = None
        for i, p in enumerate(doc):
            txt = p.get_text()
            if not langs:
                langs = re.findall(r"(?m)^\s*([A-Z]{2}) - .*?\.{4,}", txt)
            if en_page is None and re.search(r"(?m)^\s*EN - Declaration of performance\s*$", txt):
                en_page = i
        if en_page is None:
            log.add("dop", doc_id, None, "error", "no_en_page", path.name)
            continue
        page = doc[en_page]
        txt = page.get_text()
        fields: dict[str, str] = {}
        code = None
        for t in page.find_tables().tables:
            for r in t.extract():
                if not r or not r[0]:
                    continue
                k = clean_cell(r[0]).replace("\n", " ")
                v = clean_cell(r[1]).replace("\n", " | ") if len(r) > 1 and r[1] else ""
                if k.startswith("1."):
                    code = v
                elif k.startswith("2."):
                    fields["intended_use"] = v
                elif k.startswith("5."):
                    fields["avcp"] = v
                elif k.startswith("6."):
                    fields["assessment"] = v
                elif v and not k[:1].isdigit() and not k.startswith(("Ecology", "Place", "Product Manager")):
                    fields[k] = v
        ref = re.search(r"\b(C\d{3})\s+EN\b", txt)
        if ref:
            fields["dop_ref"] = ref.group(1)
        if not code:
            log.add("dop", doc_id, en_page + 1, "error", "no_code", path.name)
            continue
        eta = re.search(r"ETA-\d{2}/\d{4}", txt)
        issue = re.search(r"Place and date of issue:?\s*(.*)", txt, re.S)
        out.append(
            {
                "product_code": code,
                "code_key": codes.key(code),
                "category": cat_map.get(path.parent.name.lower(), path.parent.name.lower()),
                "issue_date": _iso_date(issue.group(1)) if issue else None,
                "eta_ref": eta.group(0) if eta else None,
                "languages": ",".join(langs) or None,
                "fields": json.dumps(fields, ensure_ascii=False),
                "doc_id": doc_id,
                "page": en_page + 1,
            }
        )
    return out


def parse_warranties(log: Log) -> list[dict]:
    out = []
    cat_map = {"fasteners": "fastener", "sleeves": "sleeve", "stress plates": "stress plate", "weld warranties": "weld"}
    for path in sorted((SETTINGS.data_dir / "Warranties").rglob("*.pdf")):
        doc_id = doc_id_for(path)
        doc = pymupdf.open(path)
        text = "\n".join(p.get_text() for p in doc)
        years_m = re.match(r"(\d+)\s*Years", path.parts[-3]) if len(path.parts) >= 3 else None
        years = int(years_m.group(1)) if years_m else None
        flat = re.sub(r"(?<=[a-zäöü])-\s*\n\s*(?=[a-zäöü])", "", text)  # undo hyphenation of words
        flat = re.sub(r"-\s*\n\s*(?=[A-Z0-9])", "-", flat)  # a code broken after its hyphen
        flat = re.sub(r"\s+", " ", flat)
        m = re.search(r"in regard to the SFS (.+?) fastening component", flat) or re.search(
            r"für die SFS Befestigungskomponente (.+?),? nachfolgend", flat
        )
        if m:
            code_txt = m.group(1).strip()
        else:  # older template: the code is the first line of page 1
            lines = [ln.strip() for ln in doc[0].get_text().splitlines() if ln.strip()]
            code_txt = lines[0] if lines else path.stem
            if re.search(r"Warranty|Gewährleistung|SFS Group", code_txt):
                code_txt = path.stem
                log.add("warranty", doc_id, 1, "warn", "code_from_filename", path.name)
        prod_codes = [c.strip() for c in re.split(r",\s+(?=[A-Za-z])|\s\+\s| and | und ", code_txt) if c.strip()] or [
            code_txt
        ]
        vd = re.search(r"©\s*SFS,?\s*(\d{2})[/-](\d{4})", text)
        if vd:
            version = f"{vd.group(2)}-{vd.group(1)}"
        else:
            fm = re.search(r"_(\d{2})-?(\d{2,4})(?:_|\.pdf)", path.name)
            version = None
            if fm:
                y = fm.group(2)
                version = f"{y if len(y) == 4 else '20' + y}-{fm.group(1)}"
            log.add("warranty", doc_id, None, "warn", "version_from_filename", f"{path.name}: {version}")
        # template = text without product codes, footer, layout (line breaks / hyphenation / spaces)
        body = re.sub(r"©\s*SFS[^\n]*", "", text)
        body = re.sub(r"[\s­-]+", "", body)
        for c in sorted({code_txt, *prod_codes}, key=len, reverse=True):
            c = re.sub(r"[\s­-]+", "", c)
            if c:
                body = body.replace(c, "")
        template_id = hashlib.sha1(body.encode("utf-8")).hexdigest()[:10]
        for c in prod_codes:
            out.append(
                {
                    "product_code": c,
                    "code_key": codes.key(c),
                    "years": years,
                    "version_date": version,
                    "template_id": template_id,
                    "category": cat_map.get(path.parent.name.lower(), path.parent.name.lower()),
                    "doc_id": doc_id,
                }
            )
    return out


# ================================================================= DB write


def _insert(con: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    con.execute(f"DELETE FROM {table}")  # noqa: S608 - table names are constants
    if not rows:
        return
    cols = [k for k in rows[0] if not k.startswith("_")]
    con.executemany(
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",  # noqa: S608
        [tuple(r.get(c) for c in cols) for r in rows],
    )


def write_db(data: dict[str, list[dict]], log: Log) -> None:
    for attempt in range(10):
        try:
            con = schema.connect(SETTINGS.db_path, create=True)
            con.execute("PRAGMA busy_timeout=30000")
            with con:
                for t in MY_TABLES:
                    _insert(con, t, data.get(t, []))
                con.execute(f"DELETE FROM validation_log WHERE tbl IN ({', '.join('?' for _ in MY_TABLES)})", MY_TABLES)
                con.executemany(
                    "INSERT INTO validation_log (tbl, doc_id, page, severity, message, payload) VALUES (?,?,?,?,?,?)",
                    [
                        (e["tbl"], e["doc_id"], e["page"], e["severity"], e["message"], e["payload"])
                        for e in log.entries
                    ],
                )
            con.close()
            return
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            time.sleep(2 + attempt)
    raise RuntimeError("database stayed locked")


# ================================================================= main


def build() -> tuple[dict[str, list[dict]], Log]:
    log = Log()
    data: dict[str, list[dict]] = {}
    timings: dict[str, float] = {}

    def step(name, fn):
        t0 = time.perf_counter()
        try:
            r = fn()
        except Exception as e:  # one parser failing must not block the rest
            log.add(name, None, None, "error", "parser_crash", f"{type(e).__name__}: {e}")
            r = None
        timings[name] = time.perf_counter() - t0
        return r

    ps = step("product_sheets", lambda: parse_product_sheets(log)) or {}
    data["product_range"] = ps.get("product_range", [])
    data["product_application"] = ps.get("product_application", [])
    data["combine_with"] = ps.get("combine_with", [])
    data["system_matrix"] = step("system_matrix", lambda: parse_system_matrix(log)) or []

    arts: list[dict] = []
    sels: list[dict] = []
    cat_root = SETTINGS.data_dir / "Catalogues"
    for sub, name, sel in (("DE", "de", True), ("IT", "it", False)):
        for p in sorted((cat_root / sub).glob("*.pdf")):
            r = step(f"catalogue_{name}", lambda p=p, name=name, sel=sel: parse_catalogue(p, name, log, selection=sel))
            if r:
                arts += r[0]
                sels += r[1]
    for p in sorted((cat_root / "FR").glob("*.pdf")):
        log.add(
            "cat_article",
            doc_id_for(p),
            None,
            "info",
            "skipped_fr",
            "FR catalogue skipped: national layout with broken/merged table headers",
        )
    log.add(
        "cat_selection",
        None,
        None,
        "info",
        "skipped_it",
        "IT selection pages use a thickness × sleeve-length matrix; not parsed",
    )
    data["cat_article"] = arts
    data["cat_selection"] = merge_mislabelled_pairs(sels, log)
    data["hardboard_predrill"] = step("hardboard", lambda: load_hardboard(log)) or []
    data["isoweld_pullthrough"] = step("isoweld", lambda: parse_isoweld(log)) or []
    data["dop"] = step("dop", lambda: parse_dops(log)) or []
    data["warranty"] = step("warranty", lambda: parse_warranties(log)) or []

    # ---- validation
    validate_product_range(data["product_range"], ps.get("_meta", []), log)
    data["cat_article"] = validate_cat_article(data["cat_article"], log)
    data["cat_selection"] = validate_cat_selection(data["cat_selection"], log)
    cross_check(data["product_range"], data["cat_article"], log)
    data["_timings"] = [timings]  # type: ignore[list-item]
    return data, log


def main() -> None:
    t0 = time.perf_counter()
    data, log = build()
    timings = data.pop("_timings")[0]
    write_db(data, log)
    print(summary(data, log))
    print("timings (s): " + ", ".join(f"{k} {v:.1f}" for k, v in timings.items()))
    print(f"total {time.perf_counter() - t0:.1f}s -> {SETTINGS.db_path}  (source: {rel_path(SETTINGS.data_dir)})")


if __name__ == "__main__":
    main()
