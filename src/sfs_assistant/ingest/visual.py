"""Facts that exist only as graphics: the catalogue's product index marks substrates with filled dots.

Text extraction keeps "<code> | | | <page>" and loses which substrate columns carry a dot (user review: "some data is
looking like this"). The dots are not plain vector circles in this PDF, so the page is rendered and each
product-row x substrate-column cell is sampled for the dot colour. Rows are the codes at the left margin, columns the
header words; both come from the page itself.

Output (../data/derived/sfs.db, nothing in the repo):
- table cat_product_index(code, code_key, family_key, substrate, cat_page, doc_id, page_pdf)
- a marker block appended to that page's text, so retrieval and the writer see the marks ("<code>: <columns>")

Run after build_pages / tables (it rewrites its own marker block idempotently):
    uv run python -m src.sfs_assistant.ingest.visual
"""

from __future__ import annotations

import re
import sqlite3
import time

import pymupdf

from ..config import SETTINGS
from ..core import codes

# header word on the index page -> substrate slot (layout vocabulary of the page, not product facts)
COLUMNS = {
    "Stahlprofil-": "steel",
    "Beton": "concrete",
    "Holz": "timber",
    "Poren-": "aerated",
    "Bims-": "pumice",
    "Kritische": "critical",
}
LABEL = {"steel": "Stahlprofiltafeln", "concrete": "Beton", "timber": "Holz", "aerated": "Porenbeton",
         "pumice": "Bimsbeton", "critical": "Kritische Untergründe"}
MARK = "[Produktindex: Markierungen aus der Grafik gelesen]"
_ROW = re.compile(r"^[A-Z]{1,5}[A-Z0-9/]*(?:-[A-Z0-9,×x/]+)+$")
ZOOM = 3


def _is_dot(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return r > 200 and g < 110 and b < 90


def parse_page(page: pymupdf.Page) -> list[tuple[str, list[str], str | None]]:
    """[(code, [substrate slots], printed catalogue page of the product)] for one index page, else []."""
    words = page.get_text("words")
    hdr = sorted(((w[0], COLUMNS[w[4]]) for w in words if w[4] in COLUMNS), key=lambda x: x[0])
    if len(hdr) < 3:
        return []
    seite = [w for w in words if w[4] == "Seite"]
    right = seite[0][0] if seite else page.rect.width - 40
    # column x-ranges: from a header word to the next one (the last one up to the "Seite" column)
    spans = [(x, (hdr[i + 1][0] if i + 1 < len(hdr) else right), s) for i, (x, s) in enumerate(hdr)]
    top = max(w[3] for w in words if w[4] in COLUMNS)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM))
    rows = [w for w in words if w[1] > top and w[0] < spans[0][0] / 2 and _ROW.match(w[4])]
    out = []
    for i, w in enumerate(rows):
        y0 = w[1] - 2
        y1 = rows[i + 1][1] - 2 if i + 1 < len(rows) else w[3] + 25
        subs = []
        for x0, x1, s in spans:
            hits = 0
            for px in range(int(x0 * ZOOM), int((x1 - 2) * ZOOM), 2):
                for py in range(int(y0 * ZOOM), int(y1 * ZOOM), 2):
                    if _is_dot(pix.pixel(px, py)[:3]):
                        hits += 1
            if hits > 3:
                subs.append(s)
        pg = next((v[4] for v in words if abs(v[1] - w[1]) < 4 and v[0] >= right - 5 and v[4].isdigit()), None)
        out.append((w[4], subs, pg))
    return out


def build(con: sqlite3.Connection) -> int:
    con.execute(
        "CREATE TABLE IF NOT EXISTS cat_product_index (code TEXT, code_key TEXT, family_key TEXT, substrate TEXT, "
        "cat_page INTEGER, doc_id TEXT, page_pdf INTEGER)"
    )
    con.execute("DELETE FROM cat_product_index")
    n = 0
    docs = con.execute("SELECT doc_id, path FROM docs WHERE path LIKE 'Catalogues/DE/%.pdf'").fetchall()
    for doc_id, path in docs:
        pdf = pymupdf.open(SETTINGS.data_dir / path)
        for pno in range(min(len(pdf), 30)):  # the index sits in the front matter
            found = parse_page(pdf[pno])
            if not found:
                continue
            lines = []
            for code, subs, pg in found:
                key = codes.key(code)
                fam = codes.split(key)[0] or key
                for s in subs:
                    con.execute("INSERT INTO cat_product_index VALUES (?,?,?,?,?,?,?)",
                                (code, key, fam, s, int(pg) if pg else None, doc_id, pno + 1))
                    n += 1
                lines.append(f"{code}: {', '.join(LABEL[s] for s in subs) or '-'}")
            row = con.execute("SELECT page_uid, text FROM pages WHERE doc_id=? AND page_pdf=?", (doc_id, pno + 1)).fetchone()
            if row:
                base = row[1].split("\n" + MARK)[0]
                con.execute("UPDATE pages SET text=?, n_chars=? WHERE page_uid=?",
                            (base + "\n" + MARK + "\n" + "\n".join(lines), len(base), row[0]))
    con.execute("INSERT INTO pages_fts(pages_fts) VALUES('rebuild')")
    con.commit()
    return n


def main() -> None:
    t0 = time.perf_counter()
    con = sqlite3.connect(SETTINGS.db_path)
    n = build(con)
    print(f"cat_product_index: {n} marks in {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
