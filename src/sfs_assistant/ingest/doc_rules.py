"""Classify every corpus file: family, role, citation title, language, version, dates, exclusion.

Rules are generic (folder names, filename regexes, first-page text patterns). No SFS facts live here:
which old document is superseded by which is expressed as path patterns, and product-level supersession
facts live in the curated CSV under SFS_DERIVED_DIR.

Two stages:
  classify(rel_path)          -> DocMeta from the path alone (cheap, deterministic)
  refine(meta, first_text, …) -> fill version / title / dates from the first page text (called after extraction)
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import PurePosixPath
from typing import Any

from .ids import doc_id_for

# ---------------------------------------------------------------- dataclass


@dataclass
class DocMeta:
    rel: str
    doc_id: str
    ext: str
    family: str
    role: str
    title: str
    lang: str | None = None
    version: str | None = None
    doc_date: str | None = None
    effective_date: str | None = None
    superseded_by: str | None = None  # doc_id, or a path regex until resolved (see SUPERSEDE_PATTERNS), or text
    exclude_reason: str | None = None
    memo_id: str | None = None  # YYYY_NNN for everything inside an FR Info folder
    memo_topic: str | None = None
    is_main_memo: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------- generic helpers

_MEMO_ID_PATTERNS = [
    re.compile(r"(?<!\d)(?P<y>(?:19|20)\d\d)\s*[_/\-]\s*(?P<n>\d{1,3})(?!\d)"),  # 2023-002, 2015/001, 2021_001
    re.compile(r"(?<!\d)(?P<n>\d{1,3})\s*[_/\-]\s*(?P<y>(?:19|20)\d\d)(?!\d)"),  # 005/2020, 02/2021, 001_2021
]


def norm_memo_id(s: str) -> str | None:
    """'2023-002' / '005/2020' / '02/2021' / 'No. 2015/001' -> 'YYYY_NNN'."""
    for pat in _MEMO_ID_PATTERNS:
        m = pat.search(s)
        if m:
            return f"{m.group('y')}_{int(m.group('n')):03d}"
    return None


_MONTHS = {
    # prefix -> month; English, German, French, Italian (matched on the first 3+ letters)
    "jan": 1,
    "gen": 1,
    "jän": 1,
    "janv": 1,
    "feb": 2,
    "fév": 2,
    "fev": 2,
    "mar": 3,
    "mär": 3,
    "mrz": 3,
    "apr": 4,
    "avr": 4,
    "may": 5,
    "mai": 5,
    "mag": 5,
    "jun": 6,
    "juin": 6,
    "giu": 6,
    "jul": 7,
    "juil": 7,
    "lug": 7,
    "aug": 8,
    "aoû": 8,
    "aou": 8,
    "ago": 8,
    "sep": 9,
    "set": 9,
    "oct": 10,
    "okt": 10,
    "ott": 10,
    "nov": 11,
    "dec": 12,
    "dez": 12,
    "déc": 12,
    "dic": 12,
}


def _month(word: str) -> int | None:
    w = word.lower().strip(".")
    if w.startswith("juil"):
        return 7
    if w.startswith("juin"):
        return 6
    if w.startswith("mars"):
        return 3
    return _MONTHS.get(w[:3])


def _iso(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


_D_WORD = re.compile(
    r"(?<!\d)(?P<d>\d{1,2})\s*(?:st|nd|rd|th)?\s*[.,]?\s*(?:of\s+)?(?P<mon>[A-Za-zÄÖÜäöüéèûô]{3,12})\.?,?\s+(?P<y>(?:19|20)\d\d)(?!\d)"
)
_D_WORD_US = re.compile(
    r"(?P<mon>[A-Za-zÄÖÜäöüéèûô]{3,12})\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,\s*(?P<y>(?:19|20)\d\d)(?!\d)"
)
_D_NUM = re.compile(r"(?<![\d.])(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>(?:19|20)\d\d)(?!\d)")
_D_ISO = re.compile(r"(?<!\d)(?P<y>(?:19|20)\d\d)[-_](?P<m>\d\d)[-_](?P<d>\d\d)(?!\d)")
_D_COMPACT = re.compile(r"(?<!\d)(?P<y>(?:19|20)\d\d)(?P<m>[01]\d)(?P<d>[0-3]\d)(?!\d)")


def parse_date(text: str) -> str | None:
    """First date found in text, as ISO. Handles '23rd of November 2018', '6st of August 2015', '10th of Oct. 2017',
    'Date: 14.01.2021', '22. February 2021', '12, May 2023', '3rd Febr. 2022', '2026-04-14'."""
    best: tuple[int, str] | None = None
    for m in _D_WORD.finditer(text):
        mon = _month(m.group("mon"))
        if mon:
            iso = _iso(int(m.group("y")), mon, int(m.group("d")))
            if iso and (best is None or m.start() < best[0]):
                best = (m.start(), iso)
            break
    for m in _D_WORD_US.finditer(text):
        mon = _month(m.group("mon"))
        if mon:
            iso = _iso(int(m.group("y")), mon, int(m.group("d")))
            if iso and (best is None or m.start() < best[0]):
                best = (m.start(), iso)
            break
    for pat in (_D_NUM, _D_ISO):
        for m in pat.finditer(text):
            iso = _iso(int(m.group("y")), int(m.group("m")), int(m.group("d")))
            if iso:
                if best is None or m.start() < best[0]:
                    best = (m.start(), iso)
                break
    return best[1] if best else None


def date_from_filename(name: str) -> str | None:
    """'_2015_08_06' / '2026_01_06 ' / '-2026-04-14' / '_20220606_' (compact, FM CoC style)."""
    m = _D_ISO.search(name)
    if m:
        iso = _iso(int(m.group("y")), int(m.group("m")), int(m.group("d")))
        if iso:
            return iso
    m = _D_COMPACT.search(name)
    if m:
        return _iso(int(m.group("y")), int(m.group("m")), int(m.group("d")))
    return None


def memo_date_from_text(p1: str) -> str | None:
    """Date printed on memo page 1: the date following 'No. …' (2015–2019) or the 'Date:' label (2020+)."""
    lines = [ln.strip() for ln in p1.splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        if re.match(r"^(Date|Datum)\s*:?", ln, re.I):
            window = " ".join([ln, *lines[i + 1 : i + 3]])
            d = parse_date(re.sub(r"^(Date|Datum)\s*:?", "", window, flags=re.I))
            if d:
                return d
    for i, ln in enumerate(lines):
        if re.match(r"^No\.\s*\d", ln):
            d = parse_date(" ".join(lines[i + 1 : i + 3]))
            if d:
                return d
    return parse_date("\n".join(lines[:15]))


def pdf_meta_date(s: str | None) -> str | None:
    """PDF creationDate 'D:20260226150758+01'00'' -> '2026-02-26'."""
    if not s:
        return None
    m = re.match(r"D?:?(\d{4})(\d{2})(\d{2})", s)
    return _iso(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


VERSION_RE = re.compile(r"(?<![A-Za-z0-9])V(\d\.\d{2})(?!\d)")


def find_version(text: str) -> str | None:
    m = VERSION_RE.search(text)
    return f"V{m.group(1)}" if m else None


_STOP = {
    "en": {"the", "and", "of", "to", "is", "for", "with", "are", "be", "this", "that", "on", "by", "or", "not"},
    "de": {
        "der",
        "die",
        "und",
        "das",
        "ist",
        "mit",
        "für",
        "nicht",
        "den",
        "von",
        "zu",
        "ein",
        "eine",
        "werden",
        "auf",
    },
    "fr": {"le", "la", "les", "et", "des", "est", "pour", "avec", "une", "du", "dans", "sur", "pas", "ou", "au"},
    "it": {"il", "di", "che", "per", "con", "una", "del", "della", "sono", "non", "gli", "dei", "nel", "alla", "è"},
    # other languages present in multilingual manuals/DoPs, so they are not mistaken for one of the four above
    "nl": {"het", "een", "van", "voor", "niet", "zijn", "worden", "naar", "wordt", "deze", "bij", "kan"},
    "da": {"og", "at", "er", "til", "med", "ikke", "på", "som", "skal", "af", "eller", "må", "kan"},
    "es": {"el", "los", "las", "que", "para", "con", "por", "del", "se", "una", "como", "debe"},
}
_WORD = re.compile(r"[a-zäöüßéèêàâùûôîçì]+", re.I)


def detect_lang(text: str, min_hits: int = 5) -> str | None:
    """Tiny stop-word language guess for de/en/fr/it (+ nl/da/es as decoys); None if too little text or unclear."""
    words = [w.lower() for w in _WORD.findall(text)]
    if not words:
        return None
    scores = {lang: sum(1 for w in words if w in sw) for lang, sw in _STOP.items()}
    lang, best = max(scores.items(), key=lambda kv: kv[1])
    if best < min_hits:
        return None
    # require a clear margin and a reasonable share of words (filters NL/DA/ES pages that share a few tokens)
    second = sorted(scores.values())[-2]
    if best < 1.5 * second or best < 0.06 * len(words):
        return None
    return lang


def lang_from_name(name: str) -> str | None:
    n = name.lower()
    pats = [
        ("de", r"(?:^|[_\s\-(])(de|dt|deutsch|german)(?:[_\s\-.)]|$)|anleitung|broschuere|leistungserkl"),
        ("en", r"(?:^|[_\s\-(])(en|english)(?:[_\s\-.)]|$)"),
        ("fr", r"(?:^|[_\s\-(])(fr-fr|francais|français)(?:[_\s\-.)]|$)"),
        ("it", r"(?:^|[_\s\-(])(it|italiano)(?:[_\s\-.)]|$)"),
    ]
    for lang, p in pats:
        if re.search(p, n):
            return lang
    return None


def comma_code(code: str) -> str:
    """Filename code -> printed code: 'BS-6.1' -> 'BS-6,1', 'BS-6_1' -> 'BS-6,1', 'IF_IG-C' -> 'IF/IG-C', x -> ×."""
    c = re.sub(r"(?<=\d)[._](?=\d)", ",", code)
    c = re.sub(r"(?<=[A-Z])_(?=[A-Z])", "/", c)
    c = re.sub(r"(?<=\d)x(?=\d)", "×", c)
    return c


def _clean_stem(stem: str) -> str:
    s = re.sub(r"[_]+", " ", stem)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- exclusion / role rules
# Each rule: (regex on the relative POSIX path, family|None, role, exclude_reason|None, superseded_by|None).
# superseded_by may be a path regex (prefixed 're:') that build_pages resolves to a doc_id from the inventory.
# Order matters: first match wins. Exclusions come before keep-rules.

EXCLUDE_RULES: list[tuple[str, str | None, str, str | None, str | None]] = [
    (r"^DISCLAIMER", "other", "excluded", "terms of use, not product documentation", None),
    (r"/New folder/", "image", "excluded", "byte-identical duplicate ('New folder')", None),
    # old international catalogue (2017 and earlier chapter copies / single pages)
    (
        r"Flat Roof Catalogue version|/Single chapters/|Flat_Roof_Katalog|Chapter_\d+_FR|_Chapter_\d"
        r"|FR Catalogue, page",
        "catalogue",
        "excluded",
        "old catalogue (superseded by Catalogues 2025 and current product sheets)",
        r"re:^Catalogues/DE/",
    ),
    # old ETA-08/0262 and its basis documents, old ETA data sheets, ETA-23/0859 v1 draft
    (
        r"ETA[\s_\-]?08[\s_\-]?0262|ETA-080262",
        "eta",
        "excluded",
        "old ETA (superseded by ETA-23/0859 v2)",
        r"re:^ETA/ETA 23-0859-v2",
    ),
    (
        r"Basic documents for ETA|Expertise|Gutachten|Evaluation-Report_ETA|values ETA 20\d\d",
        "eta",
        "excluded",
        "old ETA basis document (superseded by ETA-23/0859 v2)",
        r"re:^ETA/ETA 23-0859-v2",
    ),
    (r"ETA 23-0859-v1", "eta", "excluded", "ETA-23/0859 v1 (superseded by v2)", r"re:^ETA/ETA 23-0859-v2"),
    # duplicates of top-level folders stored inside FR Info folders
    (r"^FR Infos/.*/CoC documents/", "fm_coc", "excluded", "old FM CoC copy (reissued in 'FM CoC documents')", None),
    (
        r"^FR Infos/.*Standard values for Ym",
        "ym",
        "excluded",
        "duplicate of 'Partial safety factors Ym'",
        r"re:^Partial safety factors Ym/",
    ),
    (
        r"^FR Infos/.*Training FM Calculations with Roof Calculator\.pdf$",
        "roof_calc",
        "excluded",
        "duplicate Roof Calculator training deck (wind-load design, out of scope)",
        None,
    ),
    (
        r"^Roof Calculator FM calculations/",
        "roof_calc",
        "excluded",
        "Roof Calculator training deck (wind-load design is out of scope; mostly image-only)",
        None,
    ),
    (
        r"^FR Infos/.*/(Application images|Product- and system images)/",
        "image",
        "excluded",
        "duplicate of 'FR Images'",
        None,
    ),
    (r"_high\.jpe?g$", "image", "excluded", "duplicate of the low-resolution image", None),
    (
        r"Tools and Accessories_Product Sheet_EN_V1\.",
        "product_sheet",
        "excluded",
        "old product sheet version (superseded by Tools_and_Accessories V2.05)",
        r"re:^Product Sheets/05 Tools",
    ),
    (r"Draft_Product Sheet", "product_sheet", "excluded", "draft product sheet (superseded by current sheet)", None),
    (r"summary_warranties\.xlsx$", "warranty", "excluded", "old warranty overview (superseded by 'Warranties')", None),
    # third-party manuals and data sheets
    (r"Makita Documentation|(^|/)FEIN |bituver", "manual", "excluded", "third-party manual / data sheet", None),
    # old FEIN-based tool versions (conversion/operating instructions of the old battery tools)
    (
        r"IF240-B and IT260-B/Anlagen/|New glued adapter for IF240-B_IT260-B/Instructions/",
        "manual",
        "excluded",
        "old tool version manual (FEIN-based; superseded by current operating instructions)",
        r"re:^Operating instructions/Instructions IF240",
    ),
    (r"/WLPS Videos/", "other", "excluded", "duplicate transcript copy", None),
]

LOW_RULES: list[tuple[str, str | None]] = [
    (r"wind[ _\-]?(uplift|load|zulift)|Windlast|WLPS|Roof ?Calc|RoofNav|FM quickstart|FM Training", None),
    (r"(^|/)LA20\d{6}", None),  # lab reports
    (r"Hydrajaws|Model \d{4} ", "manual"),  # third-party tester leaflets
    (r"STS-\d{4}", None),  # accreditation certificates
    (r"pull-through values", None),  # historical design-value sets
    (r"CEN_TS \d+\.pdf$", None),  # copy of a standard
    (r"\.(jpe?g|png)$", "image"),  # photos/drawings attached to memos (no text layer)
]


def _match_rule(rel: str, rules: list[tuple[str, str | None, str, str | None, str | None]]):  # noqa: ANN202
    for pat, fam, role, reason, sup in rules:
        if re.search(pat, rel, re.I):
            return fam, role, reason, sup
    return None


# ---------------------------------------------------------------- per-folder classification

MEMO_FOLDER = re.compile(r"^(?P<id>(?:19|20)\d\d[_\-]\d{3})[ _\-]*(?P<topic>.*)$")
MAIN_MEMO_NAME = re.compile(r"FR[ _\-]?Info", re.I)

CATALOGUE_TITLES = {"de": "Flachdach-Katalog {y}", "fr": "Catalogue étanchéité {y}", "it": "Catalogo flat roof {y}"}


def _ext(rel: str) -> str:
    return PurePosixPath(rel).suffix.lower().lstrip(".")


def classify(rel: str) -> DocMeta:  # noqa: C901 - a flat list of folder rules reads best
    """Classify a file by its relative POSIX path (relative to SFS_DATA_DIR)."""
    p = PurePosixPath(rel)
    parts = p.parts
    name = p.name
    stem = p.stem
    ext = _ext(rel)
    top = parts[0] if parts else ""
    meta = DocMeta(rel=rel, doc_id=doc_id_for(rel), ext=ext, family="other", role="low", title=_clean_stem(stem))
    meta.doc_date = date_from_filename(name)

    # --- FR Info folders: memo id + topic for everything below a memo folder
    if top == "FR Infos" and len(parts) >= 3:
        mf = MEMO_FOLDER.match(parts[2])
        if mf:
            meta.memo_id = norm_memo_id(mf.group("id"))
            meta.memo_topic = mf.group("topic").strip(" _-") or None
        meta.family = "fr_info"
        meta.role = "attachment"
        meta.lang = lang_from_name(name)
        is_direct = len(parts) == 4
        if (
            is_direct
            and ext == "pdf"
            and meta.memo_id
            and (MAIN_MEMO_NAME.search(name) or re.match(r"^(?:19|20)\d\d[_\-]\d{3}", name))
        ):
            meta.is_main_memo = True
            meta.role = "memo"
            meta.title = f"FR Info {meta.memo_id}"
            meta.lang = "en"
        else:
            topic = f" (FR Info {meta.memo_id})" if meta.memo_id else ""
            meta.title = _clean_stem(stem) + topic
            if ext in {"jpg", "jpeg", "png"}:
                meta.family = "image"
            elif re.search(r"ETA[\s_\-]?\d{2}[\s_\-/]\d{4}", name):
                meta.family = "eta"
            elif re.search(r"coc|Certificate_of_Compliance", name, re.I):
                meta.family = "fm_coc"
            elif re.search(r"instruction|manual|anleitung|^BA_", name, re.I):
                meta.family = "manual"
            elif re.search(r"product sheet", name, re.I):
                meta.family = "product_sheet"
            elif ext in {"txt", "srt"} and "transcript" in name.lower():
                meta.family = "other"  # video transcript (schema has no own family)
                meta.extra["transcript"] = True
            if ext in {"txt", "srt"} and "transcript" in name.lower():
                meta.lang = meta.lang or "en"
    elif top == "Catalogues":
        lang = (parts[1].lower() if len(parts) > 2 else None) or lang_from_name(name)
        meta.family, meta.role, meta.lang = "catalogue", "core", lang
        y = re.search(r"(20\d\d)", name)
        tmpl = CATALOGUE_TITLES.get(lang or "", "Catalogue {y}")
        meta.title = tmpl.format(y=y.group(1) if y else "").strip()
    elif top == "Product Sheets":
        meta.family, meta.role, meta.lang = "product_sheet", "core", "en"
        mv = re.search(r"_V(\d\.\d{2})", stem)
        meta.version = f"V{mv.group(1)}" if mv else None
        m = re.match(r"^(?:Sarnafast[ _]|Sarnabar )?(?:Tube )?(?P<code>.+?)_Product Sheet", stem)
        if m:
            meta.title = f"Product Sheet {comma_code(m.group('code'))}"
        elif "Overview" in stem:
            meta.title = _clean_stem(re.sub(r"_(EN|DE)_V\d.*$", "", stem))
        elif "Tools" in stem:
            meta.title = "Product Sheet Tools and Accessories"
    elif top == "Hardboard recommendations":
        meta.family, meta.role, meta.lang = "hardboard", "core", lang_from_name(name) or "en"
        s = re.sub(r"^\d{4}[_\-]\d\d[_\-]\d\d\s*", "", stem)
        s = re.sub(r"_(en|de|fr|it)$", "", s)
        meta.title = _clean_stem(s)
    elif top == "isoweld Pull-through Values":
        meta.family, meta.role, meta.lang, meta.title = "isoweld_xlsx", "core", "en", _clean_stem(stem)
    elif top == "DoPs":
        meta.family, meta.role, meta.lang = "dop", "cert", "multi"
        code = re.sub(r"_Declaration of Performance$", "", stem)
        meta.title = f"DoP {comma_code(code)}"
    elif top == "Warranties":
        meta.family, meta.role, meta.lang = "warranty", "warranty", "multi"
        m = re.match(
            r"^WD-(?P<y>\d+)_(?:dt-en_(?P<v1>\d{4})_(?:Fastener|Sleeve|Stress_plate)_(?P<c1>.+)|(?P<c2>.+?)_dt-en_?(?P<v2>[\d\-]+))$",
            stem,
        )
        years = re.match(r"WD-(\d+)", stem)
        y = years.group(1) if years else "?"
        if m:
            code = m.group("c1") or m.group("c2")
            v = m.group("v1") or m.group("v2") or ""
            meta.title = f"Warranty {comma_code(code)} ({y} years)"
            meta.version = _warranty_version(v)
        else:
            mw = re.match(r"^WD-(\d+)_(?P<what>[A-Za-z]+)_dt-en_(?P<v>[\d\-]+)$", stem)
            if mw:
                meta.title = f"Warranty {mw.group('what')} ({y} years)"
                meta.version = _warranty_version(mw.group("v"))
        meta.extra["years"] = int(y) if y.isdigit() else None
    elif top == "ETA":
        meta.family, meta.role, meta.lang = "eta", "cert", "en"
        m = re.search(r"ETA[\s_\-]?(\d{2})[\s_\-](\d{4})(?:-v(\d+))?", stem)
        if m:
            meta.title = f"ETA-{m.group(1)}/{m.group(2)}" + (f" v{m.group(3)}" if m.group(3) else "")
            meta.version = f"v{m.group(3)}" if m.group(3) else None
        else:  # factory production control certificate etc.
            meta.role = "low"
            meta.title = "Certificate " + re.sub(r"-En$", "", stem)
    elif top == "FM CoC documents":
        meta.family, meta.role, meta.lang = "fm_coc", "cert", "en"
        m = re.match(r"^FM CoC_(?P<id>[A-Z]*\d+)_(?P<d>\d{8})(?:_RR\d+)?_(?P<prod>.+)$", stem)
        if m:
            meta.title = f"FM Certificate of Compliance {m.group('id')}"
            meta.version = meta.doc_date  # issue date tells reissues of the same certificate apart
            meta.extra["fm_id"] = m.group("id")
            meta.extra["fm_products"] = m.group("prod").split("_")
    elif top == "EPDs":
        meta.family, meta.role, meta.lang = "epd", "low", "en"
        m = re.search(r"EPD_(\w+)$", stem)
        meta.title = f"EPD {m.group(1)}" if m else _clean_stem(stem)
    elif top == "Operating instructions":
        meta.family, meta.role, meta.lang = "manual", "manual", "multi"
        meta.title = "Operating " + _clean_stem(stem) if stem.startswith("Instructions") else _clean_stem(stem)
    elif top == "Partial safety factors Ym":
        meta.family, meta.role, meta.lang = "ym", "low", "en"
        meta.title = "Standard values for Ym in Roof Calculator"
    elif top == "International contact sheet":
        meta.family, meta.role, meta.lang, meta.title = "contact", "low", "en", "International Contact Sheet"
    elif top == "FR Images":
        meta.family, meta.role = "image", "low"
        meta.title = "Image " + _clean_stem(re.sub(r"_(high|low)$", "", stem))

    if top == "Roof Calculator FM calculations":
        meta.title = "Training FM Calculations with Roof Calculator"

    # --- exclusions (win over everything above, except main memos)
    hit = _match_rule(rel, EXCLUDE_RULES)
    if hit and not meta.is_main_memo:
        fam, role, reason, sup = hit
        meta.family = fam or meta.family
        meta.role = role
        meta.exclude_reason = reason
        meta.superseded_by = sup
    elif top == "FR Infos" and not meta.is_main_memo:
        for pat, fam in LOW_RULES:
            if re.search(pat, rel, re.I):
                meta.role = "low"
                meta.family = fam or meta.family
                break
    return meta


def _warranty_version(v: str) -> str | None:
    """'1025' -> '10/2025', '04-2022' -> '04/2022', '1225' -> '12/2025'."""
    v = v.strip("-_")
    m = re.fullmatch(r"(\d\d)-?(\d{4})", v)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    m = re.fullmatch(r"(\d\d)(\d\d)", v)
    if m:
        return f"{m.group(1)}/20{m.group(2)}"
    return None


# ---------------------------------------------------------------- inventory-level rules


def apply_inventory_rules(metas: list[DocMeta]) -> None:
    """Rules that need the whole file list: sibling duplicates, FM CoC reissues, superseded_by resolution."""
    by_rel = {m.rel: m for m in metas}
    stems: dict[tuple[str, str], set[str]] = {}
    for m in metas:
        p = PurePosixPath(m.rel)
        stems.setdefault((str(p.parent), p.stem.lower()), set()).add(m.ext)

    for m in metas:
        if m.role == "excluded":
            continue
        p = PurePosixPath(m.rel)
        sib = stems.get((str(p.parent), p.stem.lower()), set())
        # docx copy of a PDF with the same stem (memo copies)
        if m.ext == "docx" and "pdf" in sib:
            _exclude(m, "docx copy of the PDF with the same name", None)
        # .srt subtitle twin of a .txt transcript
        if m.ext == "srt" and "txt" in sib:
            _exclude(m, "subtitle duplicate of the .txt transcript", None)

    # FM CoC: same certificate id, older date, overlapping product list -> superseded by the newer file
    fm = [m for m in metas if m.extra.get("fm_id") and m.role != "excluded"]
    for m in fm:
        newer = [
            o
            for o in fm
            if o.extra["fm_id"] == m.extra["fm_id"]
            and (o.doc_date or "") > (m.doc_date or "")
            and _products_overlap(m.extra["fm_products"], o.extra["fm_products"])
        ]
        if newer:
            newest = max(newer, key=lambda o: o.doc_date or "")
            m.superseded_by = newest.doc_id
            m.role = "low"

    # resolve 're:<path regex>' superseded_by to a doc_id
    for m in metas:
        if m.superseded_by and m.superseded_by.startswith("re:"):
            pat = re.compile(m.superseded_by[3:])
            target = next((o for o in sorted(by_rel) if pat.search(o) and by_rel[o].role != "excluded"), None)
            m.superseded_by = by_rel[target].doc_id if target else None


def _products_overlap(a: list[str], b: list[str]) -> bool:
    na = {re.sub(r"[^A-Z0-9]", "", x.upper()) for x in a if x}
    nb = {re.sub(r"[^A-Z0-9]", "", x.upper()) for x in b if x}
    if len(na) <= 1 and not any(any(c.isdigit() for c in x) for x in na):  # generic names like 'isoweld'
        return True
    return any(x.startswith(y) or y.startswith(x) for x in na for y in nb if x and y)


def _exclude(m: DocMeta, reason: str, sup: str | None) -> None:
    m.role = "excluded"
    m.exclude_reason = reason
    m.superseded_by = sup


EMPTY_TRANSCRIPT = re.compile(r"^\W*\[?\s*no spoken narration[^\]]{0,40}\]?\W*$", re.I)


def is_empty_transcript(text: str) -> bool:
    t = re.sub(r"\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,.]\d{3}", " ", text)
    t = re.sub(r"(?m)^\s*\d+\s*$", " ", t)
    t = " ".join(t.split())
    return not t or bool(EMPTY_TRANSCRIPT.match(t))


# ---------------------------------------------------------------- refinement from text


_PS_HEADER = re.compile(r"Product Sheet\s+(?P<code>.+?)\s*\|\s*V(?P<v>\d\.\d{2})")


def refine(meta: DocMeta, first_text: str, pdf_creation: str | None = None) -> None:
    """Fill fields that need the first page: product-sheet header title/version, memo date, DoP date, etc."""
    if meta.family == "product_sheet" and meta.rel.startswith("Product Sheets/"):
        m = _PS_HEADER.search(first_text)
        if m and m.group("code").strip():
            meta.title = f"Product Sheet {m.group('code').strip()}"
            meta.version = f"V{m.group('v')}"
        else:
            meta.version = meta.version or find_version(first_text)
    if meta.is_main_memo:
        d = memo_date_from_text(first_text)
        if d:
            meta.doc_date = d
            meta.extra["date_source"] = "memo_p1"
        if not meta.doc_date:
            meta.doc_date = pdf_meta_date(pdf_creation)
            meta.extra["date_source"] = "pdf_meta" if meta.doc_date else None
        m = re.search(r"No\.\s*([0-9]{1,4}\s*[/_\-]\s*[0-9]{1,4})", first_text)
        if m:
            text_id = norm_memo_id(m.group(1))
            if text_id and text_id != meta.memo_id:
                meta.extra["memo_id_text"] = text_id
    if meta.family in {"hardboard", "dop", "contact"} and not meta.doc_date:
        meta.doc_date = _labelled_date(first_text)
    if meta.family == "dop":
        meta.doc_date = (
            _labelled_date(first_text, r"(Place and date of issue:?\s*\w+|Ort und Datum der Ausstellung:?\s*\w+)")
            or meta.doc_date
        )
    if not meta.doc_date and meta.family not in {"warranty"}:
        meta.doc_date = pdf_meta_date(pdf_creation)
    if meta.family == "warranty":
        meta.doc_date = meta.doc_date or pdf_meta_date(pdf_creation)
    if not meta.version and meta.family in {"product_sheet", "epd", "manual"}:
        meta.version = find_version(first_text[:400])


def _labelled_date(text: str, label: str = r"(Date|Datum)") -> str | None:
    """First date that directly follows an occurrence of the label (the label may also occur without a date)."""
    for m in re.finditer(label + r"\s*[:,]?\s*(?P<rest>.{0,40})", text, re.I | re.S):
        d = parse_date(m.group("rest"))
        if d:
            return d
    return None


ROLES = ("core", "memo", "attachment", "cert", "warranty", "manual", "low", "excluded")
