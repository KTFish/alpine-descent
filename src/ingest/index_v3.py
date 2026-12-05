"""Compile the reviewed v2 evidence into a staged v3 retrieval database."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from statistics import median, quantiles
from typing import NamedTuple

from src.common.codes import CodeMatcher, display_code
from src.ingest.checks import check_phase7
from src.ingest.embedding import _PIECES, _chunk, _equivalents, _groups, _page_languages, input_line, input_rows
from src.ingest.manifest import _write

_SCHEMA = (
    "ALTER TABLE chunks ADD COLUMN searchable INTEGER NOT NULL DEFAULT 1 CHECK(searchable IN (0,1))",
    "ALTER TABLE chunks ADD COLUMN section_id TEXT NOT NULL DEFAULT ''",
    """CREATE TABLE chunk_copies (
        chunk_id TEXT NOT NULL REFERENCES chunks(chunk_id) ON DELETE CASCADE,
        copy_chunk_id TEXT NOT NULL,
        doc_id TEXT NOT NULL REFERENCES documents(doc_id),
        page INTEGER,
        bboxes TEXT NOT NULL,
        product_codes TEXT NOT NULL,
        PRIMARY KEY(chunk_id,copy_chunk_id)
    )""",
    """CREATE TABLE chunk_copy_context (
        chunk_id TEXT NOT NULL,
        copy_chunk_id TEXT NOT NULL,
        section_id TEXT NOT NULL,
        order_no INTEGER NOT NULL,
        location TEXT,
        heading TEXT,
        header TEXT NOT NULL,
        PRIMARY KEY(chunk_id,copy_chunk_id),
        FOREIGN KEY(chunk_id,copy_chunk_id) REFERENCES chunk_copies ON DELETE CASCADE
    )""",
    "CREATE INDEX chunk_copies_source ON chunk_copies(doc_id,page)",
    "CREATE INDEX chunk_copy_context_section ON chunk_copy_context(section_id,order_no)",
    "CREATE INDEX chunks_section ON chunks(section_id)",
    "PRAGMA user_version=3",
)

_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\U00020000-\U000323af]")
_PUA = re.compile(r"[\ue000-\uf8ff]")
_UNLABELED = re.compile(r"^Column (\d+): ", re.M)
_PARTNER_HEADINGS = {"Products to combine with", "Tools and Accessories"}
_CODE = re.compile(r'[A-Z][A-Z0-9"¼⅜]*(?:[-/][A-Z0-9"¼⅜×,]+)+|[A-Z]{1,6}\d+[A-Z0-9×,.-]*', re.I)
_TOOL_NAMES = {"ISOWELD-B", "ISOWELD-B MOBILE"}
_INSTALL = {"Fixing", "Pre-drilling", "Setting", "Installation"}
_BLANK = "not stated"
_MARKS = {
    "\uf06c": "●",
    "\uf06e": "●",
    "\uf0a7": "●",
    "\uf0e0": "→",
    "\uf02a": "✉",
}
_FR_MARKS = {"\uf03c": "●", "\uf03d": "●"}
_SYMBOL = {"\uf03c": "<", "\uf03d": "="}


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).lower().split())


def tail(heading: str | None) -> str:
    return (heading or "").rsplit(" > ", 1)[-1].strip()


def fields(text: str) -> list[tuple[str, str]]:
    return [(part[0], part[2]) for cell in text.split(" | ") if (part := cell.partition(": "))[1]]


def _folder(path: str) -> str:
    parts = PurePosixPath(path).parts
    return "/".join(parts[:2]) if parts[0] == "Catalogues" else parts[0]


def _json_list(values: Iterable[str]) -> str:
    return json.dumps(sorted(set(values)), ensure_ascii=False)


class Chunk(NamedTuple):
    chunk_id: str
    doc_id: str
    page: int | None
    location: str | None
    kind: str
    heading: str | None
    text: str
    header: str
    bboxes: str
    product_codes: str
    language: str | None
    read_by: str
    text_hash: str


@dataclass(frozen=True)
class Copy:
    chunk: Chunk
    section: str
    order: int

    @property
    def page_heading(self) -> tuple[str, int | None, str | None]:
        return (self.chunk.doc_id, self.chunk.page, self.chunk.heading)

    @property
    def table_source(self) -> tuple[str, int | None, str | None]:
        loc = self.chunk.location
        return (self.chunk.doc_id, self.chunk.page, loc.partition(";")[0] if loc else None)


def _sections(pieces: Iterable[sqlite3.Row]) -> dict[str, str]:
    result: dict[str, str] = {}
    doc, page, heading, section = None, None, None, ""
    on_page = False
    has_content = False
    for p in pieces:
        if p["kind"] in {"repeated_text", "checkbox_selected", "checkbox_unselected"}:
            continue
        same_doc = p["doc_id"] == doc
        new_page = not same_doc or p["page"] != page
        consecutive = same_doc and page is not None and p["page"] == page + 1
        path = normalized(p["heading"] or (p["text"] if p["kind"] == "heading" else ""))
        if p["kind"] in {"caption", "image"}:
            if same_doc and not new_page and path == heading:
                result[p["piece_id"]] = section
            continue
        if new_page:
            on_page = False
        explicit = p["kind"] == "heading"
        continue_section = consecutive and path and path == heading
        if (
            not same_doc
            or path != heading
            or (new_page and not continue_section)
            or (explicit and on_page and has_content)
        ):
            section = "s_" + hashlib.sha256(p["piece_id"].encode()).hexdigest()[:24]
            has_content = False
        result[p["piece_id"]] = section
        doc, page, heading = p["doc_id"], p["page"], path
        on_page = True
        has_content |= not explicit
    return result


def _glyphs(value: str, folder: str) -> str:
    font_specific = _FR_MARKS if folder == "Catalogues/FR" else _SYMBOL
    return _PUA.sub(lambda m: (_MARKS | font_specific)[m[0]], value)


def _product_links(label: str, raw: str, matcher: CodeMatcher) -> list[str]:
    if raw in _TOOL_NAMES:
        return [raw]
    if re.fullmatch(r"Sarnabar \d+(?:/\d+)?(?: Sarnabar \d+(?:/\d+)?)+", raw):
        return re.findall(r"Sarnabar \d+(?:/\d+)?", raw)
    direct = matcher.match_code(raw.removesuffix("*"))
    if direct.status == "exact" and direct.length is None:
        return list(direct.codes)
    # The printed code cell can hold several separately applicable accessories.
    cells = re.split(r'\s*;\s*|\s+(?=[A-Z][A-Z0-9"¼⅜]*[-0-9])', raw)
    codes: list[str] = []
    for cell in cells:
        val = cell.strip().rstrip("*")
        known = matcher.match_code(val)
        if known.status == "exact" and known.length is None:
            codes.extend(known.codes)
        elif _CODE.fullmatch(val) and (any(c.isdigit() for c in val) or label.casefold() == "product code"):
            codes.append(display_code(val))
    return codes


def _combination(chunk: Chunk, matcher: CodeMatcher) -> Chunk | None:
    cells = fields(chunk.text)
    if not cells:
        return chunk
    (label, raw), *other = cells
    name = tail(chunk.heading)
    if raw.startswith("Recommendations for Installation"):
        return None  # repeated table header inside the selected grid
    if raw in _INSTALL:
        heading = " > ".join([*(chunk.heading or "").split(" > ")[:-1], "Recommendations for Installation"])
        body = " | ".join(
            [f"Operating process: {raw}", *(f"Recommendation: {value}" for _, value in other if value != _BLANK)]
        )
        return chunk._replace(text=body, heading=heading, product_codes="[]")
    codes = _product_links(label, raw, matcher)
    if not codes:
        return chunk
    other = [
        ("Description" if i == 0 and re.fullmatch(r"(?:Column|Unlabelled field) 2", field) else field, value)
        for i, (field, value) in enumerate(other)
    ]
    return chunk._replace(
        text=" | ".join([f"Product code: {raw}", *(f"{field}: {value}" for field, value in other)]),
        product_codes=_json_list(codes),
        heading=chunk.heading or name,
    )


def _edition(doc: sqlite3.Row) -> tuple[int, str, tuple[int, ...]]:
    return (doc["is_latest"], doc["doc_date"] or "", tuple(map(int, re.findall(r"\d+", doc["version"] or ""))))


def _near_caption(row: Chunk, captions: list[sqlite3.Row]) -> str:
    if not (bounds := json.loads(row.bboxes)):
        return ""
    x0, y0, x1, y1 = bounds[0]["box"]
    for distance, text in sorted(
        (max(0, top - y1, y0 - bottom), str(p["text"]))
        for p in captions
        if p["bbox"]
        for left, top, right, bottom in [json.loads(p["bbox"])]
        if max(x0, left) < min(x1, right) and (top >= y1 - 3 or bottom <= y0 + 3)
    ):
        if distance <= 32 and len(text) <= 180 and not _CJK.search(text):
            return text
    return ""


def _table_context(
    row: Copy,
    tables: dict[tuple[str, int | None, str | None], Copy],
    captions: dict[tuple[str, int | None], list[sqlite3.Row]],
) -> str:
    parent = tables.get(row.table_source) if row.table_source[2] else None
    heading = tail(row.chunk.heading)
    if parent:
        cap = _near_caption(parent.chunk, captions.get((row.chunk.doc_id, row.chunk.page), []))
        return cap or heading or tail(parent.chunk.heading) or "Table " + str(parent.chunk.location).split("=")[-1]
    return heading or "Table"


def _canonical(group: list[Copy], docs: dict[str, sqlite3.Row]) -> Copy:
    return max(
        group,
        key=lambda c: (_edition(docs[c.chunk.doc_id]), c.chunk.product_codes != "[]", -c.order),
    )


def _put(
    db: sqlite3.Connection,
    groups: dict[tuple[str, str], list[Copy]],
    docs: dict[str, sqlite3.Row],
) -> None:
    page_has_rows = {c.page_heading for group in groups.values() for c in group if c.chunk.kind == "table_row"}
    tables_with_rows = {
        c.table_source for group in groups.values() for c in group if c.chunk.kind == "table_row" and c.table_source[2]
    }
    ranked = sorted(((_canonical(group, docs), group) for group in groups.values()), key=lambda record: record[0].order)
    for canonical, group in ranked:
        row = canonical.chunk
        codes = _json_list(code for copy in group for code in json.loads(copy.chunk.product_codes))
        searchable = int(
            row.kind != "table"
            or all(
                copy.page_heading not in page_has_rows and copy.table_source not in tables_with_rows for copy in group
            )
        )
        db.execute(
            "INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (*row._replace(product_codes=codes), searchable, canonical.section),
        )
        for copy in group:
            c = copy.chunk
            db.execute(
                "INSERT INTO chunk_copies VALUES (?,?,?,?,?,?)",
                (
                    row.chunk_id,
                    c.chunk_id,
                    c.doc_id,
                    c.page,
                    c.bboxes,
                    c.product_codes,
                ),
            )
            db.execute(
                "INSERT INTO chunk_copy_context VALUES (?,?,?,?,?,?,?)",
                (
                    row.chunk_id,
                    c.chunk_id,
                    copy.section,
                    copy.order,
                    c.location,
                    c.heading,
                    c.header,
                ),
            )


def _copy_groups(pieces: list[sqlite3.Row], sections: dict[str, str]) -> Iterable[list[sqlite3.Row]]:
    for group in _groups(pieces):
        pending: list[sqlite3.Row] = []
        for piece in group:
            if pending and sections.get(pending[-1]["piece_id"]) != sections.get(piece["piece_id"]):
                yield pending
                pending = []
            pending.append(piece)
        if pending:
            yield pending


def prepare(index: Path, repo: Path) -> None:
    if not check_phase7(index, repo):
        raise SystemExit("Phase 7 must pass before building v3.")
    staged = index / "embedding-input.part"
    with closing(sqlite3.connect(index / "sfs.sqlite")) as db, db:
        db.row_factory = sqlite3.Row
        if db.execute("PRAGMA user_version").fetchone()[0]:
            raise SystemExit("Stage v3 from the reviewed v2 database.")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        docs = {r["doc_id"]: r for r in db.execute("SELECT * FROM documents")}
        folders = {d: _folder(json.loads(r["file_paths"])[0]) for d, r in docs.items()}
        before = Counter(folders[doc_id] for (doc_id,) in db.execute("SELECT doc_id FROM chunks"))
        matcher = CodeMatcher(
            (r[0] for r in db.execute("SELECT product_code FROM products")),
            db.execute("SELECT alias,product_code FROM product_aliases"),
        )
        pieces = db.execute(_PIECES).fetchall()
        captions: dict[tuple[str, int | None], list[sqlite3.Row]] = defaultdict(list)
        for p in pieces:
            if p["kind"] == "caption":
                captions[p["doc_id"], p["page"]].append(p)
        sections = _sections(pieces)
        equivalents, languages = _equivalents(db), _page_languages(db)
        copies, dropped, changed = [], [], []
        affected: dict[str, Counter[tuple[str, int | None]]] = defaultdict(Counter)
        glyph_counts: Counter[tuple[str, str]] = Counter()
        fixes: list[tuple[str, str, str, str]] = []
        generic_left: Counter[str] = Counter()
        for i, group in enumerate(_copy_groups(pieces, sections), 1):
            raw = Chunk(*_chunk(group, equivalents, languages))
            folder = folders[raw.doc_id]
            location = (json.loads(docs[raw.doc_id]["file_paths"])[0], raw.page)
            clean = []
            for p in group:
                if _CJK.search(p["text"]):
                    dropped.append(p["piece_id"])
                    affected["CJK pieces removed"][location] += 1
                    continue
                value = _glyphs(p["text"], folder)
                if value != p["text"]:
                    glyph_counts.update((folder, glyph) for glyph in _PUA.findall(p["text"]))
                    affected["Glyph repairs"][location] += 1
                    changed.append((value, p["piece_id"]))
                clean.append((p, value))
            if not clean:
                continue
            row = raw._replace(text="\n\n".join(value for _, value in clean))
            if len(clean) != len(group):
                surviving = Chunk(*_chunk([p for p, _ in clean], equivalents, languages))
                row = row._replace(
                    bboxes=surviving.bboxes,
                    product_codes=surviving.product_codes,
                    read_by=surviving.read_by,
                )
            if row.kind == "table_row" and folder == "Product Sheets" and tail(row.heading) in _PARTNER_HEADINGS:
                revised = _combination(row, matcher)
                if revised is None:
                    dropped.append(group[0]["piece_id"])
                    affected["Embedded installation headers removed"][location] += 1
                    continue
                if revised != row:
                    affected["Product sheet link or installation rows repaired"][location] += 1
                    row = row._replace(text=revised.text, heading=revised.heading, product_codes=revised.product_codes)
            if (
                folder == "Catalogues/DE"
                and row.page == 229
                and tail(row.heading) == "Werkzeuge und Zubehör"
                and row.kind in {"table", "table_row"}
                and row.location
                and row.location.partition(";")[0] == "table=1"
            ):
                row = row._replace(heading=f"{row.heading} > Produktübersicht")
                affected["Catalogue navigation grid identified"][location] += 1
            if row.kind == "table_row" and row.text.startswith("Column 1:"):
                generic_left[folder] += 1
                body = " | ".join(_UNLABELED.sub(r"Unlabelled field \1: ", part) for part in row.text.split(" | "))
                row = row._replace(text=body)
                affected["Rows with unnamed column positions"][location] += 1
            if row.heading != raw.heading:
                lead = raw.header.removesuffix(f" | {raw.heading}]")
                row = row._replace(header=f"{lead} | {row.heading}]")
            if len(group) == 1 and (
                row.heading != raw.heading or row.text != raw.text or row.product_codes != raw.product_codes
            ):
                fixes.append((row.text, row.heading or "", row.product_codes, group[0]["piece_id"]))
            if docs[row.doc_id]["doc_type"] == "dop":
                row = row._replace(
                    product_codes=_json_list(
                        [*json.loads(row.product_codes), *json.loads(docs[row.doc_id]["product_codes"])]
                    )
                )
            section = sections.get(group[0]["piece_id"])
            if section is None:
                section = "s_" + hashlib.sha256(group[0]["piece_id"].encode()).hexdigest()[:24]
            if row.heading != raw.heading:
                section = "s_" + hashlib.sha256(f"{section}/{row.heading}".encode()).hexdigest()[:24]
            copies.append(Copy(row, section, i))
        handled = {piece for _, piece in changed} | set(dropped)
        for piece, doc_id, page, value in db.execute("SELECT piece_id,doc_id,page,text FROM text_pieces"):
            if piece in handled:
                continue
            path = json.loads(docs[doc_id]["file_paths"])[0]
            if _CJK.search(value):
                dropped.append(piece)
                affected["CJK pieces removed"][path, page] += 1
            elif glyphs := _PUA.findall(value):
                folder = folders[doc_id]
                changed.append((_glyphs(value, folder), piece))
                glyph_counts.update((folder, glyph) for glyph in glyphs)
                affected["Glyph repairs"][path, page] += 1
        tables = {c.table_source: c for c in copies if c.chunk.kind == "table" and c.table_source[2]}
        groups: dict[tuple[str, str], list[Copy]] = defaultdict(list)
        for c in copies:
            row = c.chunk
            title = _table_context(c, tables, captions) if row.kind == "table_row" else ""
            header = row.header
            if title and title not in header.rsplit(" | ", 1)[-1]:
                header = header[:-1] + f" | {title}]"
            body = normalized(row.text)
            row = row._replace(
                header=_glyphs(header, folders[row.doc_id]),
                text_hash=hashlib.sha256(" ".join(row.text.split()).encode()).hexdigest(),
            )
            groups[row.kind, body].append(Copy(row, c.section, c.order))
        db.execute("DELETE FROM chunks")
        for sql in _SCHEMA:
            db.execute(sql)
        _put(db, groups, docs)
        db.executemany("DELETE FROM text_pieces WHERE piece_id=?", ((p,) for p in dropped))
        db.executemany("UPDATE text_pieces SET text=? WHERE piece_id=?", changed)
        db.executemany("UPDATE text_pieces SET text=?,heading=NULLIF(?,''),product_codes=? WHERE piece_id=?", fixes)
        verify_db(db)
        with staged.open("wb") as output:
            for chunk_id, passage in input_rows(db):
                output.write(input_line(chunk_id, passage))
        report = _report(db, groups, before, folders, affected, glyph_counts, generic_left)
    staged.replace(index / "embedding-input.jsonl")
    _write(index / "reports" / "retrieval-ingest-v3.md", report)


def verify_db(db: sqlite3.Connection) -> None:
    queries = {
        "Chunk missing copies": """SELECT 1 FROM chunks c WHERE NOT EXISTS (
            SELECT 1 FROM chunk_copies k WHERE k.chunk_id=c.chunk_id)""",
        "Chunk missing its canonical copy": """SELECT 1 FROM chunks c WHERE NOT EXISTS (
            SELECT 1 FROM chunk_copies k JOIN chunk_copy_context x USING(chunk_id,copy_chunk_id)
            WHERE k.chunk_id=c.chunk_id AND k.copy_chunk_id=c.chunk_id AND k.doc_id=c.doc_id
              AND k.page IS c.page AND x.section_id=c.section_id)""",
        "Orphan or invalid provenance": "PRAGMA foreign_key_check",
        "Searchable whole table with rows": """SELECT 1 FROM chunks t WHERE t.kind='table' AND t.searchable=1
            AND EXISTS(SELECT 1 FROM chunks r WHERE r.kind='table_row'
            AND r.doc_id=t.doc_id AND r.page IS t.page AND r.heading IS t.heading)""",
        "Blank section": "SELECT 1 FROM chunks WHERE section_id IS NULL OR section_id=''",
    }
    for problem, query in queries.items():
        if db.execute(query).fetchone():
            raise ValueError(problem)
    identities = set()
    for kind, text, heading, codes in db.execute("SELECT kind,text,heading,product_codes FROM chunks"):
        identity = (kind, normalized(text))
        if identity in identities:
            raise ValueError("Duplicate canonical text")
        identities.add(identity)
        if _CJK.search(text) or _PUA.search(text):
            raise ValueError("Unresolved CJK or private-use character")
        if (
            kind == "table_row"
            and tail(heading) in _PARTNER_HEADINGS | {"Kombinierbare Produkte", "Werkzeuge und Zubehör"}
            and not json.loads(codes)
        ):
            raise ValueError("Combination row without a code")


def _report(
    db: sqlite3.Connection,
    groups: dict[tuple[str, str], list[Copy]],
    before: Counter[str],
    folders: dict[str, str],
    affected: dict[str, Counter[tuple[str, int | None]]],
    glyphs: Counter[tuple[str, str]],
    generic_left: Counter[str],
) -> str:
    after = Counter(folders[d] for (d,) in db.execute("SELECT doc_id FROM chunks"))
    search = Counter(folders[d] for (d,) in db.execute("SELECT doc_id FROM chunks WHERE searchable=1"))
    sizes: dict[str, list[int]] = defaultdict(list)
    for doc, size in db.execute("""SELECT k.doc_id,sum(length(c.text))
        FROM chunk_copy_context x JOIN chunk_copies k USING(chunk_id,copy_chunk_id) JOIN chunks c USING(chunk_id)
        GROUP BY k.doc_id,x.section_id"""):
        sizes[folders[doc]].append(size)
    n_copies = sum(map(len, groups.values()))
    lines = [
        "# Retrieval ingestion v3",
        "",
        "## A · Canonical chunks",
        "",
        f"- {before.total():,} v2 chunks → {after.total():,} canonical chunks and {n_copies:,} citable copies.",
        "- Canonical choice uses current status, document date, numeric version, code presence, then reading order.",
        "- The key uses NFKC, lowercase and collapsed whitespace, scoped to kind. "
        "Copy-specific tags and citation bounds remain available.",
        "",
        "| Folder | v2 | Canonical | Searchable |",
        "|---|---:|---:|---:|",
        *(f"| {f} | {before[f]:,} | {after[f]:,} | {search[f]:,} |" for f in sorted(before.keys() | after.keys())),
        "",
        "### Largest groups",
        "",
        "| Count | Kind | Copy folders |",
        "|---:|---|---|",
    ]
    for copies in sorted(groups.values(), key=len, reverse=True)[:10]:
        distribution = Counter(folders[c.chunk.doc_id] for c in copies)
        parts = ", ".join(f"{name} ({n})" for name, n in distribution.most_common())
        lines.append(f"| {len(copies):,} | {copies[0].chunk.kind} | {parts} |")
    tables = dict(db.execute("SELECT searchable,count(*) FROM chunks WHERE kind='table' GROUP BY searchable"))
    lines += [
        "",
        "## B · Table search units",
        "",
        f"- {tables.get(0, 0):,} canonical whole tables are citation-only. {tables.get(1, 0):,} stay searchable "
        "because their source copies have no indexed rows.",
        "- Row headers use a nearby printed caption, the heading path, or the table's page-local identifier "
        "where no title was recognized.",
        "",
        "## C · Sections",
        "",
        "- Row IDs preserve canonical source order. Every source occurrence also has a section and order "
        "in chunk_copy_context.",
        "- Sections can continue onto a consecutive page with the same heading. "
        "A heading repeated after page content starts another block.",
        "- Section sizes count body characters across each source occurrence and include whole tables.",
        "",
        "| Folder | Sections | Median characters | p95 characters |",
        "|---|---:|---:|---:|",
    ]
    for name, lengths in sorted(sizes.items()):
        p95 = quantiles(lengths, n=100, method="inclusive")[94] if len(lengths) > 1 else lengths[0]
        lines.append(f"| {name} | {len(lengths):,} | {median(lengths):,.0f} | {p95:,.0f} |")
    lines += [
        "",
        "## D · Source repairs",
        "",
        f"- {generic_left.total():,} input rows still lacked verified column labels. "
        "They use explicitly unnamed field positions while preserving values.",
        "- Installation instructions found in product-link grids use their own heading and labels. "
        "Repeated installation header rows were removed.",
        "- OCR pieces containing CJK were excluded. Other pieces in the same chunk remain available.",
        "",
        "| Code point | Font | Mapping |",
        "|---|---|---|",
        "| U+F06E | Wingdings-Regular | ● |",
        "| U+F03C | Webdings in the French catalogue | ● |",
        "| U+F03D | Webdings in the French catalogue | ● |",
        "| U+F0E0 | WingdingsOOEnc | → |",
        "| U+F0A7 | WingdingsOOEnc | ● |",
        "| U+F02A | Wingdings-Regular, PDF form appearance | ✉ |",
        "",
        "### Occurrences by folder",
        "",
        "| Folder | Code point | Count |",
        "|---|---|---:|",
        *(f"| {f} | U+{ord(g):04X} | {n:,} |" for (f, g), n in sorted(glyphs.items())),
    ]
    for name, places in sorted(affected.items()):
        lines.extend(["", f"### {name} ({places.total():,})", ""])
        pages: dict[str, list[str]] = defaultdict(list)
        for (path, page), count in sorted(places.items(), key=lambda item: (item[0][0], item[0][1] or 0)):
            pages[path].append(f"{page or 'n/a'} ({count})")
        lines.extend(f"- {p} · {', '.join(ns)}" for p, ns in pages.items())
    lines.extend(["", "## E · Product fact tables", "", "Pending the fact-table port.", ""])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    prepare(args.index, args.repo)


if __name__ == "__main__":
    main()
