"""Build the `docs` and `pages` tables (+ FTS) of SFS_DERIVED_DIR/sfs.db from the raw corpus.

Run:  uv run python -m src.sfs_assistant.ingest.build_pages

- classify every file (doc_rules), extract text per document in a process pool, write SQLite in the main process
- only touches its own tables (docs, pages, pages_fts, aliases, supersession, own validation_log rows):
  the fact-table builders write to the same database file
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from ..config import SETTINGS
from ..core import codes
from . import doc_rules, schema
from .doc_rules import DocMeta
from .ids import rel_path

MIN_PAGE_CHARS = 15
MIN_PDF_LETTERS = 50  # scanned pages often keep only a running header/footer (~40 chars): not indexable
MEMO_COVER_LETTERS = 250  # 2020+ memos have a cover p1 (title/issue/date only); header carries that already
XLSX_MAX_ROWS = 200
PS_HEADINGS = [
    "Application",
    "Material",
    "Approvals",
    "Product Range",
    "Sika Private Label Range",
    "Features and Benefits",
    "Features & Benefits",
    "Products to combine with",
    "Tools and Accessories",
    "Recommendations for Installation",
    "Technical data",
    "Scope of delivery",
]
_PS_HEAD_SET = {h.lower(): h for h in PS_HEADINGS}
_DOP_LANG = re.compile(r"^\s*([A-Z]{2})\s+-\s+\S")
_SRT_TIME = re.compile(r"^\s*\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->.*$", re.M)


# ---------------------------------------------------------------- text cleaning


def clean_page_text(text: str) -> str:
    """Drop logo noise (runs of >=3 single-letter lines, blank lines allowed inside the run), trim lines."""
    lines = [ln.rstrip() for ln in text.replace("\r", "").split("\n")]
    keep = [True] * len(lines)
    i = 0
    n = len(lines)
    while i < n:
        if _single_letter(lines[i]):
            j = i
            letters = []
            while j < n and (_single_letter(lines[j]) or not lines[j].strip()):
                if _single_letter(lines[j]):
                    letters.append(j)
                j += 1
            if len(letters) >= 3:
                for k in range(i, j):
                    keep[k] = False
            i = max(j, i + 1)
        else:
            i += 1
    out = [ln.strip() for ln, k in zip(lines, keep, strict=True) if k and ln.strip()]
    return "\n".join(out)


def _single_letter(line: str) -> bool:
    s = line.strip()
    return len(s) == 1 and s.isalpha()


def _letters(text: str) -> int:
    return sum(1 for c in text if c.isalpha())


# ---------------------------------------------------------------- extraction (worker side)


def _pdf_pages(path: Path) -> tuple[list[str], str | None]:
    import pymupdf

    with pymupdf.open(path) as doc:
        texts = [pg.get_text() for pg in doc]
        created = doc.metadata.get("creationDate") if doc.metadata else None
    return texts, created


def _ps_sections(text: str) -> str | None:
    found: list[str] = []
    for ln in text.split("\n"):
        h = _PS_HEAD_SET.get(ln.strip().lower())
        if h and h not in found:
            found.append(h)
    return ", ".join(found) or None


def _printed_numbers(texts: list[str]) -> tuple[list[int], int]:
    """Detect printed page numbers (bare integer in the first/last 3 lines, close to the PDF page number).
    Returns per-page printed numbers and the dominant offset (pdf - printed)."""
    offsets: Counter[int] = Counter()
    per_page: list[int | None] = []
    for i, t in enumerate(texts, start=1):
        lines = [ln.strip() for ln in t.split("\n") if ln.strip()]
        cand = None
        for ln in lines[:3] + lines[-3:]:
            if re.fullmatch(r"\d{1,4}", ln) and abs(int(ln) - i) <= 20:
                cand = int(ln)
                break
        per_page.append(cand)
        if cand is not None:
            offsets[i - cand] += 1
    if len(texts) < 8 or not offsets:  # too few pages to trust bare numbers (figure labels look the same)
        return list(range(1, len(texts) + 1)), 0
    # per-page detected number wins (offsets drift between language sections); otherwise the offset of the
    # nearest preceding detected page (or the first detected one for leading pages)
    printed: list[int] = []
    first_off = next(i - c for i, c in enumerate(per_page, start=1) if c is not None)
    cur = first_off
    for i, c in enumerate(per_page, start=1):
        if c is not None:
            cur = i - c
            printed.append(c)
        else:
            printed.append(i - cur if i - cur >= 1 else i)
    uniform = len(offsets) == 1
    return printed, (next(iter(offsets)) if uniform else 0)


_LANG_MARK = re.compile(r"^([A-Z]{2})(?:-[a-z]{2})?$")
_LANG_CODES = frozenset(
    "EN DE FR IT ES NL DA FI CZ CS HU NO PL SE SV PT SK SI SL HR LT LV EE ET RO TR RU GR EL BG".split()  # noqa: SIM905
)


def _page_lang(text: str) -> str | None:
    """Language marker line ('EN', 'NL-be') near the top of a manual page, else stop-word detection.
    Pages listing several language codes are language indexes -> 'multi'."""
    lines = text.split("\n")
    if sum(1 for ln in lines if (m := _LANG_MARK.match(ln.strip())) and m.group(1) in _LANG_CODES) >= 3:
        return "multi"
    for ln in lines[:5]:
        m = _LANG_MARK.match(ln.strip())
        if m and m.group(1) in _LANG_CODES:
            return m.group(1).lower()
    return doc_rules.detect_lang(text)


def extract(job: dict[str, Any]) -> dict[str, Any]:
    """Worker: extract page records for one document. Returns plain data (picklable)."""
    path = Path(job["abs"])
    fam, ext = job["family"], job["ext"]
    res: dict[str, Any] = {"rel": job["rel"], "pages": [], "n_pages": None, "created": None, "head": "", "flags": {}}
    try:
        if ext == "pdf":
            raw, created = _pdf_pages(path)
            res["n_pages"] = len(raw)
            res["created"] = created
            texts = [clean_page_text(t) for t in raw]
            res["head"] = "\n".join(t for t in texts[:3] if t)[:15000]  # DoP issue date sits at the end of p3
            pages = _pdf_page_records(fam, texts, res)
        elif ext == "docx":
            pages = [(1, 1, None, None, _docx_text(path))]
            res["n_pages"] = 1
        elif ext == "pptx":
            pages = [(1, 1, None, None, _pptx_text(path))]
            res["n_pages"] = 1
        elif ext == "xlsx":
            pages = [(1, 1, None, None, _xlsx_text(path))]
            res["n_pages"] = 1
        elif ext in {"txt", "srt"}:
            t = path.read_text(encoding="utf-8", errors="replace")
            if ext == "srt":
                t = _SRT_TIME.sub("", t)
            if doc_rules.is_empty_transcript(t):
                res["flags"]["empty_transcript"] = True
                pages = []
            else:
                pages = [(1, 1, None, None, "\n".join(ln.strip() for ln in t.splitlines() if ln.strip()))]
            res["n_pages"] = 1
        else:  # images and anything else: no text layer (no OCR at this stage)
            pages = []
        if ext != "pdf":
            res["head"] = pages[0][4][:6000] if pages else ""
        min_letters = MIN_PDF_LETTERS if ext == "pdf" else 1
        res["pages"] = [
            p for p in pages if len(p[4].replace(" ", "")) >= MIN_PAGE_CHARS and _letters(p[4]) >= min_letters
        ]
    except Exception as e:  # noqa: BLE001 - one broken file must not stop the build
        res["error"] = f"{type(e).__name__}: {e}"
    return res


def _pdf_page_records(fam: str, texts: list[str], res: dict[str, Any]) -> list[tuple]:
    recs: list[tuple] = []
    if fam == "dop":
        for i, t in enumerate(texts, start=1):
            if i == 2:
                recs.append((i, i, "languages", "multi", t))
                continue
            head = t.split("\n")[:12]
            code = next((m.group(1) for ln in head if (m := _DOP_LANG.match(ln))), None)
            if code in {"EN", "DE"}:
                recs.append((i, i, code, code.lower(), t))
        return recs
    if fam == "manual":
        printed, off = _printed_numbers(texts)
        res["flags"]["page_offset"] = off
        langs = [_page_lang(t) for t in texts]
        # pages without a language signal (parts tables, figures) inherit EN when both neighbours are EN
        known = [(i, lg) for i, lg in enumerate(langs) if lg]
        for i, lg in enumerate(langs):
            if lg is None:
                prev = next((x for j, x in reversed(known) if j < i), None)
                nxt = next((x for j, x in known if j > i), None)
                if prev == "en" and nxt == "en":
                    langs[i] = "en"
        en = [i for i, lg in enumerate(langs) if lg == "en"]
        non_en = [lg for lg in langs if lg and lg != "en"]
        if en and non_en:
            for i in en:
                recs.append((i + 1, printed[i], "EN", "en", texts[i]))
        else:  # single-language or undetectable: keep all, mark language per page
            res["flags"]["manual_lang_fallback"] = True
            for i, t in enumerate(texts):
                recs.append((i + 1, printed[i], None, langs[i], t))
        return recs
    for i, t in enumerate(texts, start=1):
        section = _ps_sections(t) if fam == "product_sheet" else None
        recs.append((i, i, section, None, t))
    return recs


def _docx_text(path: Path) -> str:
    import docx

    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for tbl in d.tables:
        for row in tbl.rows:
            cells = []
            for c in row.cells:
                ct = c.text.strip()
                if ct and (not cells or cells[-1] != ct):
                    cells.append(ct)
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _pptx_text(path: Path) -> str:
    from pptx import Presentation

    prs = Presentation(str(path))
    out = []
    for n, slide in enumerate(prs.slides, start=1):
        bits = []
        for shp in slide.shapes:
            if shp.has_text_frame:
                t = shp.text_frame.text.strip()
                if t:
                    bits.append(t)
            if getattr(shp, "has_table", False) and shp.has_table:
                for row in shp.table.rows:
                    bits.append(" | ".join(c.text.strip() for c in row.cells if c.text.strip()))
        if bits:
            out.append(f"[Slide {n}]\n" + "\n".join(bits))
    return "\n\n".join(out)


def _xlsx_text(path: Path) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out: list[str] = []
    budget = XLSX_MAX_ROWS
    for ws in wb.worksheets:
        if budget <= 0:
            break
        rows_out = []
        for row in ws.iter_rows(values_only=True):
            vals = [_fmt_cell(v) for v in row]
            vals = [v for v in vals if v]
            if not vals:
                continue
            rows_out.append(" | ".join(vals))
            budget -= 1
            if budget <= 0:
                break
        if rows_out:
            out.append(f"[Sheet {ws.title}]\n" + "\n".join(rows_out))
    wb.close()
    return "\n\n".join(out)


def _fmt_cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:g}"
    return str(v).strip()


# ---------------------------------------------------------------- main-process assembly


def _warranty_template_key(text: str, title: str) -> str:
    t = text
    m = re.match(r"Warranty (.+?) \(", title)
    if m:
        code = m.group(1)
        for form in {code, code.replace(",", "."), code.replace("×", "x"), code.replace(",", ".").replace("×", "x")}:
            t = t.replace(form, " ")
    t = re.sub(r"\S*\d\S*", " ", t)
    # letters only: line-break hyphenation ('fasten-\ning') and spacing differ between otherwise identical files
    t = re.sub(r"[^a-zäöüß]", "", t.lower())
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:8]


def _page_codes(text: str) -> str:
    keys = {codes.key(c) for c in codes.candidates(text)}
    keys = {k for k in keys if len(k) >= 3 and re.search(r"\d", k) and re.search(r"[A-Z]", k)}
    return " ".join(sorted(keys))


def _header(meta: DocMeta, printed: int | None, section: str | None) -> str:
    parts = [meta.title, meta.version or meta.doc_date or "", f"p. {printed}" if printed else "", section or ""]
    return " | ".join(p for p in parts if p)


def inventory(data_dir: Path) -> list[DocMeta]:
    files = sorted(rel_path(p) for p in data_dir.rglob("*") if p.is_file())
    metas = [doc_rules.classify(r) for r in files]
    doc_rules.apply_inventory_rules(metas)
    return metas


def build(data_dir: Path | None = None, db_path: Path | None = None, workers: int | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    data_dir = data_dir or SETTINGS.data_dir
    db_path = db_path or SETTINGS.db_path
    metas = inventory(data_dir)
    by_rel = {m.rel: m for m in metas}
    log: list[tuple[str, str | None, int | None, str, str, str | None]] = []

    # sanity: exactly one main memo per memo folder that has PDFs
    memo_folders: dict[str, list[DocMeta]] = defaultdict(list)
    for m in metas:
        if m.memo_id:
            memo_folders[m.memo_id].append(m)
    for mid, ms in sorted(memo_folders.items()):
        mains = [m for m in ms if m.is_main_memo]
        if len(mains) != 1 and any(m.ext == "pdf" for m in ms):
            log.append(
                (
                    "docs",
                    None,
                    None,
                    "warn",
                    f"memo {mid}: {len(mains)} main memo PDFs",
                    json.dumps([m.rel for m in mains]),
                )
            )

    jobs = [
        {"abs": str(data_dir / m.rel), "rel": m.rel, "family": m.family, "ext": m.ext}
        for m in metas
        if m.role != "excluded" and m.ext not in {"jpg", "jpeg", "png"}
    ]
    t_ex = time.perf_counter()
    import os

    n_workers = workers or min(20, max(2, (os.cpu_count() or 4) - 2))
    with ProcessPoolExecutor(max_workers=n_workers) as ex:
        results = {r["rel"]: r for r in ex.map(extract, jobs, chunksize=4)}
    t_ex = time.perf_counter() - t_ex

    # refine metadata from text, flags
    for rel, r in results.items():
        m = by_rel[rel]
        if r.get("error"):
            log.append(("docs", m.doc_id, None, "error", f"extraction failed: {r['error']}", rel))
        doc_rules.refine(m, r.get("head") or "", r.get("created"))
        if r["flags"].get("empty_transcript"):
            m.role, m.exclude_reason = "excluded", "empty transcript ([No spoken narration])"
            r["pages"] = []
        if "memo_id_text" in m.extra:
            log.append(
                ("docs", m.doc_id, 1, "warn", f"memo id in text {m.extra['memo_id_text']} != folder {m.memo_id}", rel)
            )
        if m.memo_id is None and m.family == "fr_info":
            log.append(("docs", m.doc_id, None, "warn", "FR Info file outside a memo folder", rel))

    # effective dates: attachments inherit the memo date
    memo_date = {m.memo_id: m.doc_date for m in metas if m.is_main_memo}
    for m in metas:
        if m.memo_id:
            m.effective_date = memo_date.get(m.memo_id) or m.doc_date
        else:
            m.effective_date = m.doc_date

    # page records
    seen_warranty: set[str] = set()
    page_rows: list[tuple] = []
    for m in sorted(metas, key=lambda x: x.rel):
        r = results.get(m.rel)
        if not r or m.role == "excluded":
            continue
        langs_seen: Counter[str] = Counter()
        for page_pdf, printed, section, lang, text in r["pages"]:
            if m.is_main_memo and page_pdf == 1 and len(r["pages"]) >= 2 and _letters(text) < MEMO_COVER_LETTERS:
                continue  # cover page only (title/issue/date); it would outrank the content page in BM25
            if m.family == "warranty":
                tid = _warranty_template_key(text, m.title)
                if tid in seen_warranty:
                    continue
                seen_warranty.add(tid)
                lang = doc_rules.detect_lang(text) or lang
                section = f"warranty template {tid} ({(lang or '?').upper()})"
            if lang is None:
                lang = m.lang if m.lang in {"de", "en", "fr", "it"} else doc_rules.detect_lang(text)
            if lang:
                langs_seen[lang] += 1
            if m.is_main_memo:
                section = m.memo_topic
            page_rows.append(
                (
                    m.doc_id,
                    page_pdf,
                    printed,
                    section,
                    lang,
                    _header(m, printed, section),
                    text,
                    _page_codes(text),
                    len(text),
                )
            )
        if m.lang is None and langs_seen:
            m.lang = langs_seen.most_common(1)[0][0]
        m.extra["n_indexed"] = sum(1 for p in r["pages"])
        if r["flags"].get("page_offset") is not None:
            m.extra["page_offset"] = r["flags"]["page_offset"]
        if r["flags"].get("manual_lang_fallback"):
            log.append(("pages", m.doc_id, None, "info", "manual: no language split, kept all pages", m.rel))

    # duplicate citation titles among indexed docs
    titles = Counter((m.title, m.version) for m in metas if m.role != "excluded")
    for (t, v), c in titles.items():
        if c > 1 and not t.startswith("Image "):
            rels = [m.rel for m in metas if (m.title, m.version) == (t, v) and m.role != "excluded"]
            log.append(("docs", None, None, "warn", f"duplicate citation label '{t}, {v}' x{c}", json.dumps(rels)))

    # ---- write
    con = schema.connect(db_path, create=True)
    con.execute("PRAGMA busy_timeout=60000")
    with con:
        con.execute("DELETE FROM pages")
        con.execute("DELETE FROM docs")
        con.execute("DELETE FROM validation_log WHERE tbl IN ('docs','pages')")
        con.executemany(
            "INSERT INTO docs(doc_id,path,family,role,title,lang,version,doc_date,effective_date,superseded_by,"
            "exclude_reason,n_pages,page_offset) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    m.doc_id,
                    m.rel,
                    m.family,
                    m.role,
                    m.title,
                    m.lang,
                    m.version,
                    m.doc_date,
                    m.effective_date,
                    m.superseded_by,
                    m.exclude_reason,
                    (results.get(m.rel) or {}).get("n_pages"),
                    m.extra.get("page_offset", 0),
                )
                for m in metas
            ],
        )
        con.executemany(
            "INSERT INTO pages(doc_id,page_pdf,page_printed,section,lang,header,text,codes,n_chars) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            page_rows,
        )
        con.executemany(
            "INSERT INTO validation_log(tbl,doc_id,page,severity,message,payload) VALUES (?,?,?,?,?,?)", log
        )
        con.execute("INSERT INTO pages_fts(pages_fts) VALUES('rebuild')")

    # aliases + supersession (separate modules; supersession only if the curated CSV exists)
    from . import aliases, load_supersession

    n_alias = aliases.load(con)
    sup_stats = load_supersession.load(con) if load_supersession.CSV_PATH.exists() else {"rows": 0}
    fts_rows = con.execute("SELECT count(*) FROM pages_fts").fetchone()[0]
    con.close()

    stats = {
        "docs": len(metas),
        "by_family_role": Counter(f"{m.family}/{m.role}" for m in metas),
        "excluded": sum(1 for m in metas if m.role == "excluded"),
        "pages": len(page_rows),
        "fts_rows": fts_rows,
        "chars": sum(r[-1] for r in page_rows),
        "aliases": n_alias,
        "supersession": sup_stats,
        "warnings": [x for x in log if x[3] in {"warn", "error"}],
        "extract_s": round(t_ex, 1),
        "total_s": round(time.perf_counter() - t0, 1),
    }
    return stats


def main() -> None:
    stats = build()
    print(f"docs: {stats['docs']}  excluded: {stats['excluded']}")
    fam: dict[str, Counter[str]] = defaultdict(Counter)
    for k, v in stats["by_family_role"].items():
        f, r = k.split("/")
        fam[f][r] += v
    for f in sorted(fam):
        print(f"  {f:14s} " + "  ".join(f"{r}={n}" for r, n in sorted(fam[f].items())))
    print(f"pages indexed: {stats['pages']}  fts rows: {stats['fts_rows']}  chars: {stats['chars']:,}")
    print(f"aliases: {stats['aliases']}  supersession: {stats['supersession']}")
    for w in stats["warnings"]:
        print("  WARN", w[3], w[1] or "", w[4], (w[5] or "")[:160])
    print(f"time: extract {stats['extract_s']} s, total {stats['total_s']} s")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
