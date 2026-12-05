"""Port generation facts from the reviewed source copies in the v3 database."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

from src.common.codes import display_code, key, split
from src.ingest.fact_schema import FACT_SCHEMA
from src.ingest.index_v3 import fields, normalized, tail
from src.ingest.product_evidence import CHANGES
from src.ingest.reviewed_tables import _LEGEND

_FACTS = (
    "product_range",
    "product_application",
    "combine_with",
    "system_matrix",
    "cat_article",
    "cat_selection",
    "hardboard_predrill",
    "isoweld_pullthrough",
    "supersession",
    "aliases",
)
_SOURCES = """
SELECT c.kind,coalesce(t.text,c.text) AS text,k.doc_id,k.page,k.product_codes,x.location,x.heading,x.order_no,
       d.file_paths,d.doc_type,d.product_codes AS document_codes
FROM chunk_copies k JOIN chunks c USING(chunk_id)
JOIN chunk_copy_context x USING(chunk_id,copy_chunk_id) JOIN documents d ON d.doc_id=k.doc_id
LEFT JOIN text_pieces t ON t.piece_id=(
    SELECT p.piece_id FROM text_pieces p
    WHERE p.doc_id=k.doc_id AND p.page IS k.page AND p.location=x.location AND p.kind=c.kind
    ORDER BY p.order_no,p.piece_id LIMIT 1
)
WHERE c.kind IN ('table','table_row','sheet_row') ORDER BY x.order_no
"""
_CODE_LABEL = re.compile(
    r"^(?:product(?: code)?|bezeichnung|désignation|codice(?: prodotto)?|code produit)(?: \(column \d+\))?$",
    re.I,
)
_ARTICLE_LABEL = re.compile(
    r"mat(?:erial)?\.? no|art(?:\.|-|\s)*(?:nr|no)|n[°r.]?\.? (?:matériel|materiale)|réf[.é]", re.I
)
_PU_LABEL = re.compile(r"^(?:pu\b|vpe\b|q\.tà\b|cond\b|quantité\b|uv\b)", re.I)
_SUBSTRATES = (
    "Steel",
    "Timber",
    "Concrete",
    "Structural concrete",
    "Aerated concrete",
    "Aluminium",
    "Steel deck",
    "Plywood",
    "Wood",
    "OSB",
    "Profiled steel",
    "Masonry",
    "Lightweight concrete",
)
_SUB_PATTERN = re.compile(
    r"\s*(?:" + "|".join(sorted(map(re.escape, _SUBSTRATES), key=len, reverse=True)) + r")\b",
    re.I,
)


def _present(value: str | None) -> str | None:
    return value if value and normalized(value) not in {"not stated", "-", "–", "—"} else None


def _number(value: str | None) -> float | None:
    if value and re.fullmatch(r"\s*-?\d+(?:[.,]\d+)?(?:\s*mm)?\s*", value):
        return float(value.lower().removesuffix("mm").strip().replace(",", "."))
    return None


def _integer(value: str | None) -> int | None:
    if not value:
        return None
    if re.fullmatch(r"\d{1,3}(?:[.,' \u202f\u2009\u00a0]\d{3})+", value):
        value = re.sub(r"\D", "", value)
    return int(value) if re.fullmatch(r"\d+", value) else None


def _article(value: str | None) -> str | None:
    return value if value and re.fullmatch(r"\d{5,7}", value) else None


def _cite(row: sqlite3.Row) -> dict[str, Any]:
    return {"doc_id": row["doc_id"], "page": row["page"], "page_pdf": row["page"]}


def _find(cols: dict[str, str], label: re.Pattern[str]) -> str | None:
    return next((value for name, value in cols.items() if label.search(name) and _present(value)), None)


def _family(row: sqlite3.Row) -> str | None:
    codes = json.loads(row["document_codes"])
    heading = (row["heading"] or "").split(" > ", 1)[0]
    return next((str(code) for code in codes if key(code) == key(heading)), str(codes[0]) if len(codes) == 1 else None)


def _family_values(family: str) -> dict[str, str]:
    return {"family_code": family, "family_key": key(family)}


def _measure(cols: dict[str, str], label: str) -> float | None:
    return _number(_find(cols, re.compile(label, re.I)))


def _range(row: sqlite3.Row, family: str, cols: dict[str, str]) -> dict[str, Any] | None:
    raw = _find(cols, _CODE_LABEL)
    art = _article(_find(cols, _ARTICLE_LABEL))
    pu = _integer(_find(cols, _PU_LABEL))
    if not raw or not (art or pu) or not re.search(r"[A-Za-z]", raw) or not re.search(r"\d", raw):
        return None
    code = display_code(raw.rstrip("*"))
    code_key = key(code)
    length = _measure(cols, r"^(?:l[\s.]*(?:\(|\[|mm|$)|length|länge|longueur|lunghezza)")
    family_key, encoded_length = split(code_key)
    if length is None and family_key == key(family):
        length = encoded_length
    issues = []
    if raw.endswith("*"):
        issues.append("Source variant has a footnote")
    if art is None and _find(cols, _ARTICLE_LABEL):
        issues.append("Material number is incomplete or ambiguous")
    extra_labels = {
        name: value
        for name, value in cols.items()
        if _present(value) and not (_CODE_LABEL.search(name) or _ARTICLE_LABEL.search(name) or _PU_LABEL.search(name))
    }
    return {
        **_cite(row),
        **_family_values(family),
        "product_code": code,
        "code_key": code_key,
        "length_mm": length,
        "tl_mm": _measure(cols, r"^(?:tl\b|thread length)"),
        "d_mm": _measure(cols, r"^(?:d\b|diameter|ø)"),
        "pu": pu,
        "material_no": art,
        "extra": json.dumps(extra_labels, ensure_ascii=False) if extra_labels else None,
        "issues": json.dumps(issues, ensure_ascii=False) if issues else None,
        "valid": int(not issues),
    }


def _combine(row: sqlite3.Row, family: str, cols: dict[str, str]) -> Iterator[dict[str, Any]]:
    desc = cols.get("Description", "")
    labels = {
        "sleeve": "sleeve",
        "stress plate": "stress plate",
        "steel bar": "steel bar",
        "tube": "sleeve",
        "fastener": "fastener",
        "pad": "accessory",
        "rivet": "fastener",
        "bit": "tool",
        "drill": "tool",
        "drive bar": "tool",
        "adapter": "tool",
        "tool": "tool",
        "socket": "tool",
    }
    token = re.search(r"\b(" + "|".join(labels) + r")s?\b", desc, re.I)
    for code in json.loads(row["product_codes"]):
        kind = "sleeve+stress plate" if "+" in code else labels[token[1].lower()] if token else "other"
        yield {
            **_cite(row),
            **_family_values(family),
            "partner_code": code,
            "partner_key": key(code),
            "partner_type": "tool" if tail(row["heading"]) == "Tools and Accessories" else kind,
            "description": _present(desc),
        }


def _substrates(first: str, rest: list[str]) -> list[str]:
    if normalized(first) == "substrate":
        return [value if _present(value) else "" for value in rest]
    remaining = re.sub(r"(?i)^substrate\s+", "", first).strip()
    matches = list(_SUB_PATTERN.finditer(remaining))
    if "".join(m[0] for m in matches) == remaining:
        return [m[0].strip() for m in matches]
    return [remaining] if not any(_present(v) for v in rest) and len(rest) == 1 else []


def _application(rows: list[sqlite3.Row], family: str) -> Iterator[dict[str, Any]]:
    grid = [list(dict(fields(row["text"])).values()) for row in rows]
    for i, values in enumerate(grid):
        if not values or not re.match(r"^substrate(?:$| (?!quality|thickness))", values[0], re.I):
            continue
        substrates = _substrates(values[0], values[1:])
        details = {}
        for fields_ in grid[i + 1 :]:
            if not fields_:
                continue
            if normalized(fields_[0]).startswith(("substrate ", "setting depth", "pre-drilling", "drill hole")):
                details[fields_[0]] = fields_[1:]
            elif details:
                break
        if not details or not substrates or max(map(len, details.values())) != len(substrates):
            continue
        for j, sub in enumerate(substrates):
            if not sub:
                continue
            data = {name: vals[j] for name, vals in details.items() if j < len(vals) and _present(vals[j])}
            yield {
                **_cite(rows[i]),
                **_family_values(family),
                "substrate": sub,
                "quality": _find(data, re.compile(r"^substrate quality", re.I)),
                "thickness": _find(data, re.compile(r"^substrate thickness", re.I)),
                "setting_depth": _find(data, re.compile(r"^setting depth", re.I)),
                "extra": json.dumps(data, ensure_ascii=False) if data else None,
            }
        return


def _matrix(row: sqlite3.Row) -> Iterator[dict[str, Any]]:
    header, *entries = [line.split(" | ") for line in row["text"].splitlines()]
    legend = {item[0]: item[3:] for item in _LEGEND}
    for body in entries:
        if len(body) != len(header):
            continue
        substrate, material, fastener = body[:3]
        variants = fastener.split("/")
        if not all(re.search(r"\d", variant) for variant in variants):
            variants = [fastener]
        for name, mark in zip(header[3:], body[3:], strict=True):
            system, layout, kind, comp = name.split(" / ", 3)
            match = re.search(r"\s([123])\)$", comp)
            footnote = f"{match[1]}: {legend[match[1]]}" if match else None
            component = comp[: match.start()] if match else comp
            for code in variants:
                yield {
                    **_cite(row),
                    "substrate": substrate,
                    "fastener_material": material,
                    "fastener_code": code,
                    "fastener_key": key(code),
                    "system": system,
                    "kind": f"{layout} / {kind}",
                    "component_code": component,
                    "component_key": key(component),
                    "footnote": footnote,
                    "recommended": int(mark in {"•", "●"}),
                }


def _cat_groups(cols: dict[str, str]) -> dict[str, dict[str, str]]:
    groups: dict[str, dict[str, str]] = defaultdict(dict)
    ungrouped = ""
    for name, val in cols.items():
        if not _present(val):
            continue
        section, sep, label = name.rpartition(" / ")
        if not sep:
            label = name
            for prefix in ("Fastener ", "Sleeve "):
                if label.startswith(prefix):
                    section = prefix.strip()
                    label = label.removeprefix(prefix)
                    break
        if not section and _CODE_LABEL.fullmatch(label) and "code" in groups[ungrouped]:
            ungrouped = name
        group = groups[section or ungrouped]
        if normalized(label) == "code" and (art := _article(val)) and group.get("code"):
            group["art"] = art
        elif _CODE_LABEL.fullmatch(label) or normalized(label) == "code":
            group["code"] = val
        elif _ARTICLE_LABEL.search(label) and (art := _article(val)):
            group["art"] = art
        elif _PU_LABEL.search(label):
            group["pu"] = val
        elif re.match(r"^(?:length|länge|longueur|lunghezza|l mm)", label, re.I):
            group["length"] = val
        elif normalized(label) in {"beschreibung", "description", "descrizione", "anwendungshinweis"}:
            group["description"] = val
    return groups


def _selection_substrates(db: sqlite3.Connection) -> dict[tuple[str, int], str]:
    # The selection chapter's printed contents name each substrate and its first page.
    starts: dict[str, dict[int, str]] = defaultdict(dict)
    for doc, text in db.execute("""
        SELECT t.doc_id,t.text FROM text_pieces t JOIN documents d USING(doc_id)
        WHERE t.kind='table_row' AND t.text LIKE 'Befestigungsuntergrund:%'
          AND json_extract(d.file_paths,'$[0]') LIKE 'Catalogues/DE/%'
    """):
        labels = dict(fields(text))
        if (page := _integer(labels.get("Seite"))) is not None:
            starts[doc][page] = labels["Befestigungsuntergrund"]
    result = {}
    for doc, contents in starts.items():
        first_pages = sorted(contents)
        if len(first_pages) < 2:
            continue
        (end,) = db.execute(
            """
            SELECT min(page) FROM text_pieces WHERE doc_id=? AND page>?
            AND kind='table' AND heading LIKE '% > Produktübersicht'
        """,
            (doc, first_pages[-1]),
        ).fetchone()
        if end is None:
            continue
        for page in range(first_pages[0], end):
            result[doc, page] = contents[first_pages[bisect_right(first_pages, page) - 1]]
    return result


def _model(code: str | None) -> str | None:
    if code:
        return re.sub(r"[×x]\d{2,4}(n?)$", r"\1", display_code(code))
    return None


def _catalogue(
    row: sqlite3.Row, cols: dict[str, str], substrate: str | None, plate: str | None
) -> Iterator[tuple[str, dict[str, Any]]]:
    catalogue = Path(json.loads(row["file_paths"])[0]).parts[1].lower()
    context = {**_cite(row), "catalogue": catalogue}
    groups = _cat_groups(cols)
    for data in groups.values():
        if raw := data.get("code"):
            code = raw.rstrip("*")
            ck = key(code)
            if "art" in data and re.search(r"\d", code) and re.search(r"[A-Za-z]", code):
                yield (
                    "cat_article",
                    {
                        **context,
                        "product_code": code,
                        "code_key": ck,
                        "family_key": split(ck)[0],
                        "length_mm": _number(data.get("length")),
                        "pu": _integer(data.get("pu")),
                        "art_no": data["art"],
                        "description": data.get("description"),
                    },
                )
    cl = _integer(_find(cols, re.compile(r"^cl\s*(?:max\.?\s*)?\[mm\]", re.I)))
    if cl is None:
        return
    sleeve = next((data for name, data in groups.items() if name.lower().startswith(("sleeve", "tülle"))), {})
    cl_min = _integer(_find(cols, re.compile(r"^cl min", re.I)))
    for name, fastener in groups.items():
        selected = fastener.get("code")
        if fastener is sleeve or not selected:
            continue
        variant = re.sub(r"^Befestiger\s*", "", name) if name.startswith("Befestiger ") else ""
        limits = f"CL min {cl_min} mm" if cl_min is not None else ""
        # A printed fastener/plate model can contain a slash. Only split an explicit sleeve prefix.
        assembly = re.match(r"(?i)^((?:RP|R[GH]?|ASTL|FI-R|TPA)[-\d][^/]*)/([^/]+)$", selected)
        sleeve_code = sleeve.get("code") or (assembly[1] if assembly else None)
        yield (
            "cat_selection",
            {
                **context,
                "system_header": tail(row["heading"]),
                "cl_max_mm": cl,
                "substrate": substrate,
                "stress_plate": plate,
                "fastener_family": _model(assembly[2] if assembly else selected),
                "sleeve_family": _model(sleeve_code),
                "sleeve_code": sleeve_code,
                "sleeve_pu": _integer(sleeve.get("pu")),
                "sleeve_art": sleeve.get("art"),
                "fastener_code": selected,
                "fastener_pu": _integer(fastener.get("pu")),
                "fastener_art": fastener.get("art"),
                "variant": "; ".join(filter(None, (variant, limits))) or None,
            },
        )


def _hardboard(row: sqlite3.Row, cols: dict[str, str], footnote: str | None) -> Iterator[dict[str, Any]]:
    for label, value in cols.items():
        if label.startswith("Cover board ") and " / Roof board " in label:
            cover, roof = label.removeprefix("Cover board ").split(" / Roof board ", 1)
        elif label.startswith("Hard top layer "):
            cover, roof = None, label.removeprefix("Hard top layer ")
        else:
            continue
        if not _present(value):
            continue
        yield {
            **_cite(row),
            "board": tail(row["heading"]),
            "cover_mm": _present(cover),
            "roof_mm": _present(roof),
            "system": cols["Fastening system"],
            "membrane": cols["Membrane"],
            "material": cols["Fastener material"],
            "value": value,
            "footnote": footnote if value == "N/A" else None,
        }


def _thickness(value: str | None) -> float | None:
    if value and (match := re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*mils?", value, re.I)):
        return round(float(match[1].replace(",", ".")) * 0.0254, 3)
    return _number(value)


def _isoweld(rows: list[sqlite3.Row]) -> Iterator[dict[str, Any]]:
    values = [(row, dict(fields(row["text"]))) for row in rows]
    label_cols: dict[str, str] = {}
    factors: dict[str, dict[str, float]] = defaultdict(dict)
    after_units = False
    extra = ("lab_order", "x_mean", "s", "k", "f5", "w_char", "gamma_m")
    for row, vals in values:
        if vals.get("D") == "(mm)":
            after_units = True
            continue
        if not after_units:
            label_cols.update({col: val for col, val in vals.items() if val in {"PVC", "TPO", "EPDM"}})
            for name in ("cdyn", "cexc"):
                if name in normalized(vals.get("A", "")):
                    for i, label in label_cols.items():
                        if (number := _number(vals.get(i))) is not None:
                            factors[label][name] = number
            continue
        if vals.get("A") and vals.get("B") and (vals.get("L") or vals.get("M")):
            extras: dict[str, str | float | None] = {
                name: vals.get(col) for name, col in zip(extra, "EFGHIJK", strict=True)
            }
            extras.update(factors.get(vals["A"].partition("/")[0].strip(), {}))
            yield {
                "doc_id": row["doc_id"],
                "page": None,
                "row_no": int(row["location"].rsplit("=", 1)[1]),
                "type": vals["A"],
                "name": vals["B"],
                "oem": vals.get("C"),
                "thickness_raw": vals.get("D"),
                "thickness_mm": _thickness(vals.get("D")),
                "design_n": _number(vals.get("L")),
                "limited_n": _number(vals.get("M")),
                "comment": vals.get("N"),
                "extra": json.dumps(extras, ensure_ascii=False),
            }


_RENAMES = {
    "2016_006": {"IT260": "isotak 260"},
    "2017_011": {"R48": "R48-3N", "RP48": "RP48-3N"},
    "2021_001": {
        "R50": "R45",
        "RP50": "RP45",
        "RG50": "RG45",
        "RH50": "RH45",
        "MW-40-FH/IWF-5,2×L": "IWF-T-B40-5,2×L",
    },
    "2024_002": {"RP48": "RP48n", "RP50": "RP50n", "RP75": "RP75n"},
}
_REPLACED_BY = {"IW-T-5,0": "IWF-5,2", "IG-6,0": "TS-T25-6,0"}


def _changes(db: sqlite3.Connection) -> Iterator[dict[str, Any]]:
    verified = db.execute("""SELECT pc.*,json_extract(d.file_paths,'$[0]') AS source
        FROM product_changes pc JOIN documents d ON d.doc_id=pc.source_doc_id WHERE pc.checked_by_hand=1""")
    for row in verified:
        issue = re.search(r"(?<!\d)20\d{2}_\d{3}(?!\d)", row["source"])
        if not issue:
            continue
        code = row["product_code"]
        event = next(
            (
                e
                for e in CHANGES
                if e.issue == issue[0] and e.change == row["change"] and key(code) in map(key, e.codes)
            ),
            None,
        )
        if not event:
            continue
        old = _RENAMES.get(event.issue, {}).get(code, code)
        new = _REPLACED_BY.get(code, code) if event.change != "discontinued" else None
        source = next(
            (
                text
                for (text,) in db.execute(
                    "SELECT text FROM text_pieces WHERE doc_id=? AND page=? ORDER BY order_no",
                    (row["source_doc_id"], event.page),
                )
                if normalized(event.marker) in normalized(text)
            ),
            None,
        )
        yield {
            "memo_id": event.issue,
            "effective_date": row["change_date"],
            "change_type": event.change,
            "old_code": old,
            "old_key": key(old),
            "new_code": new,
            "new_key": key(new) if new else None,
            "scope_note": row["detail"],
            "doc_id": row["source_doc_id"],
            "page": event.page,
            "quote": source,
        }


def _aliases(db: sqlite3.Connection) -> Iterator[dict[str, Any]]:
    rows = db.execute("""SELECT a.*, d.language, d.doc_type
        FROM product_aliases a JOIN documents d ON d.doc_id=a.source_doc_id
        ORDER BY d.is_latest DESC,d.doc_date DESC,a.source_doc_id""")
    values: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        lang = (row["language"] or "und").lower()
        values[row["alias"], lang if len(lang) == 2 else "und"].append(row)
    for (term, lang), choices in values.items():
        if len({r["product_code"] for r in choices}) != 1:
            continue
        row = choices[0]
        pages = db.execute(
            "SELECT page,text FROM text_pieces WHERE doc_id=? AND page IS NOT NULL ORDER BY page,order_no",
            (row["source_doc_id"],),
        )
        page = next(
            (p for p, value in pages if normalized(term) in normalized(value)),
            1 if row["doc_type"] == "product_sheet" else None,
        )
        if page is None:
            # Some reviewed aliases are printed with spelling variations across the same issue.
            page = db.execute(
                "SELECT page FROM supersession WHERE doc_id=? AND (old_key=? OR new_key=?) ORDER BY page LIMIT 1",
                (row["source_doc_id"], key(term), key(row["product_code"])),
            ).fetchone()
            page = page[0] if page else None
        if page is not None:
            yield {
                "term": term,
                "lang": lang,
                "canon": row["product_code"],
                "doc_id": row["source_doc_id"],
                "page": page,
            }


def _insert(db: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
    names = ",".join(row)
    placeholders = ",".join("?" for _ in row)
    db.execute(f"INSERT INTO {table} ({names}) VALUES ({placeholders})", tuple(row.values()))


def _selection_plates(db: sqlite3.Connection) -> dict[tuple[str, int, str], str]:
    plates: dict[tuple[str, int, str], set[str]] = defaultdict(set)
    for doc, page, heading, text in db.execute("""
        SELECT t.doc_id,t.page,t.heading,t.text
        FROM text_pieces t JOIN documents d USING(doc_id)
        WHERE d.doc_type='catalogue' AND t.kind='table_row' AND t.heading LIKE '% > Auswahl Lastverteilteller'
    """):
        if code := _find(dict(fields(text)), _CODE_LABEL):
            plates[doc, page, heading.rpartition(" > ")[0]].add(code)
    return {source: next(iter(codes)) for source, codes in plates.items() if len(codes) == 1}


def build(db_file: Path) -> dict[str, int]:
    with closing(sqlite3.connect(db_file)) as db, db:
        db.row_factory = sqlite3.Row
        if db.execute("PRAGMA user_version").fetchone()[0] != 3:
            raise ValueError("Product facts require a v3 database.")
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("BEGIN IMMEDIATE;\n" + FACT_SCHEMA)
        for table in _FACTS:
            db.execute(f"DELETE FROM {table}")
        applications: dict[tuple[str, int, str], list[sqlite3.Row]] = defaultdict(list)
        sheets: dict[str, list[sqlite3.Row]] = defaultdict(list)
        substrates = _selection_substrates(db)
        plates = _selection_plates(db)
        notes = dict(
            db.execute("""SELECT t.doc_id,t.text FROM text_pieces t JOIN documents d USING(doc_id)
            WHERE d.doc_type='hardboard' AND t.kind='footnote' AND t.text LIKE 'N/A:%'""")
        )
        for row in db.execute(_SOURCES):
            path = json.loads(row["file_paths"])[0]
            name, kind = tail(row["heading"]), row["kind"]
            cols = dict(fields(row["text"]))
            if row["doc_type"] == "product_sheet" and kind == "table_row" and (family := _family(row)):
                if name in {"Products to combine with", "Tools and Accessories"}:
                    for fact in _combine(row, family, cols):
                        _insert(db, "combine_with", fact)
                if "Range" in name and (range_fact := _range(row, family, cols)):
                    _insert(db, "product_range", range_fact)
                if name == "Application" and row["page"] == 1 and row["location"]:
                    applications[row["doc_id"], row["page"], row["location"].partition(";")[0]].append(row)
            elif row["doc_type"] == "catalogue" and kind == "table_row":
                doc_page = (row["doc_id"], row["page"])
                parent = (row["heading"] or "").rpartition(" > ")[0]
                for table, fact in _catalogue(row, cols, substrates.get(doc_page), plates.get((*doc_page, parent))):
                    _insert(db, table, fact)
            elif kind == "table" and name == "Compatibility matrix" and "System and Product Overview" in path:
                for fact in _matrix(row):
                    _insert(db, "system_matrix", fact)
            elif row["doc_type"] == "hardboard" and kind == "table_row":
                for fact in _hardboard(row, cols, notes.get(row["doc_id"])):
                    _insert(db, "hardboard_predrill", fact)
            elif path.endswith("/isoweld Pull-through Values.xlsx") and (row["location"] or "").startswith(
                "sheet=Values;"
            ):
                sheets[row["doc_id"]].append(row)
        for rows in applications.values():
            family = _family(rows[0])
            if family:
                for fact in _application(rows, family):
                    _insert(db, "product_application", fact)
        for rows in sheets.values():
            for fact in _isoweld(rows):
                _insert(db, "isoweld_pullthrough", fact)
        for table, parser in (("supersession", _changes), ("aliases", _aliases)):
            for fact in parser(db):
                _insert(db, table, fact)
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("A fact row has invalid provenance.")
        return {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in _FACTS}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args()
    for table, n in build(args.db).items():
        print(f"{table} {n:,}")


if __name__ == "__main__":
    main()
