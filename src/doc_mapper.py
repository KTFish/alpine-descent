"""Tag schemas, deterministic Q6 identifier extraction, and tag-to-resource mapping."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, Field
from resources import get_path

CORPUS_ROOT_ELEMENT = "raw/SFS_HackApertus_Basel_2026"
CORPUS_ROOT_REL = f"resources/{CORPUS_ROOT_ELEMENT}"
FALLBACK_MAPPED_PATHS: list[str] = ["Product Sheets", "Catalogues"]

LanguageCode = Literal["DE", "EN", "FR", "IT"]

ProductTag = Literal[
    "overview",
    "fasteners",
    "sleeves",
    "stress_plates",
    "tools",
    "sika",
    "catalogues",
    "operating_instructions",
]

MaterialTag = Literal[
    "steel",
    "wood",
    "concrete",
    "hardboard",
    "isoweld_pullthrough",
    "safety_factors_ym",
]

DocClassTag = Literal[
    "product_sheets",
    "catalogues",
    "operating_instructions",
    "design_rules",
    "dops",
    "eta",
    "fm_coc",
    "epds",
    "warranties",
    "fr_infos",
]

PRODUCT_TAG_VALUES: tuple[str, ...] = get_args(ProductTag)
MATERIAL_TAG_VALUES: tuple[str, ...] = get_args(MaterialTag)
DOC_CLASS_TAG_VALUES: tuple[str, ...] = get_args(DocClassTag)

PRODUCT_TAG_PATHS: dict[ProductTag, tuple[str, ...]] = {
    "overview": ("Product Sheets/01 System & Product Overview",),
    "fasteners": ("Product Sheets/02 Fasteners",),
    "sleeves": ("Product Sheets/03 Sleeves",),
    "stress_plates": ("Product Sheets/04 Stress Plates",),
    "tools": ("Product Sheets/05 Tools & Accessories", "Operating instructions"),
    "sika": ("Product Sheets/06 Sika Private Label",),
    "catalogues": ("Catalogues",),
    "operating_instructions": ("Operating instructions",),
}

MATERIAL_TAG_PATHS: dict[MaterialTag, tuple[str, ...]] = {
    "steel": ("Product Sheets/01 System & Product Overview", "Product Sheets/02 Fasteners"),
    "wood": ("Product Sheets/01 System & Product Overview", "Product Sheets/02 Fasteners"),
    "concrete": ("Product Sheets/01 System & Product Overview", "Product Sheets/02 Fasteners"),
    "hardboard": ("Hardboard recommendations",),
    "isoweld_pullthrough": ("isoweld Pull-through Values",),
    "safety_factors_ym": ("Partial safety factors Ym",),
}

DOC_CLASS_TAG_PATHS: dict[DocClassTag, tuple[str, ...]] = {
    "product_sheets": ("Product Sheets",),
    "catalogues": ("Catalogues",),
    "operating_instructions": ("Operating instructions",),
    "design_rules": (
        "Hardboard recommendations",
        "isoweld Pull-through Values",
        "Partial safety factors Ym",
    ),
    "dops": ("DoPs",),
    "eta": ("ETA",),
    "fm_coc": ("FM CoC documents",),
    "epds": ("EPDs",),
    "warranties": ("Warranties",),
    "fr_infos": ("FR Infos",),
}

# Only per-SKU directories are filtered by Q6 product_codes / board_brands.
# Overview, design-rule, and catalogue directories are preserved unfiltered.
PER_SKU_DIRS: frozenset[str] = frozenset(
    {
        "Product Sheets/02 Fasteners",
        "Product Sheets/03 Sleeves",
        "Product Sheets/04 Stress Plates",
        "Product Sheets/06 Sika Private Label",
        "DoPs",
        "Warranties",
        "FR Infos",
    }
)

_SKU_CODE_RE = re.compile(
    r"\b([A-Z]{2,4}(?:-[A-Z0-9]{1,5})*-\d+(?:[.,]\d+)?(?:[×x*]\d+)?|[A-Z]{2,4}\d{2,3}[A-Za-z]?)\b"
)

_BOARD_BRAND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Knauf Aquapanel", re.compile(r"\b(?:knauf\s+)?aquapanel\b", re.IGNORECASE)),
    ("DensDeck", re.compile(r"\b(?:georgia\s+pacific\s+)?densdeck\b", re.IGNORECASE)),
    ("PowerPanel H2O", re.compile(r"\b(?:fermacell\s+)?power\s*panel(?:\s*h2o)?\b", re.IGNORECASE)),
    ("Solarrock", re.compile(r"\b(?:rockwool\s+)?solarrock\b", re.IGNORECASE)),
    ("Knauf", re.compile(r"\bknauf\b", re.IGNORECASE)),
    ("Fermacell", re.compile(r"\bfermacell\b", re.IGNORECASE)),
    ("Rockwool", re.compile(r"\brockwool\b", re.IGNORECASE)),
    ("Georgia Pacific", re.compile(r"\bgeorgia\s+pacific\b", re.IGNORECASE)),
)

_LANG_MARKERS: dict[LanguageCode, tuple[str, ...]] = {
    "DE": (
        "welche",
        "welcher",
        "welches",
        "gibt",
        "kostet",
        "muss",
        "passt",
        "unsere",
        "tülle",
        "schraube",
        "vorbohren",
        "drehzahl",
        "empfiehlt",
        "länge",
        "stück",
        "materialnummer",
        "windsoglast",
        "deckplatte",
        "holz",
    ),
    "IT": (
        "qual",
        "quale",
        "quali",
        "valore",
        "estrazione",
        "calcestruzzo",
        "della",
        "degli",
        "delle",
        "fissaggio",
        "fissaggi",
        "acciaio",
        "legno",
        "vite",
        "viti",
        "prezzo",
    ),
    "FR": (
        "quel",
        "quelle",
        "quels",
        "quelles",
        "est-ce",
        "comment",
        "combien",
        "pour",
        "avec",
        "dans",
        "acier",
        "bois",
        "béton",
        "vis",
        "douille",
        "plaquette",
        "prix",
    ),
    "EN": (
        "what",
        "where",
        "which",
        "does",
        "difference",
        "between",
        "price",
        "supply",
        "how",
        "fastener",
        "fasteners",
        "sleeve",
        "concrete",
        "steel",
        "wood",
    ),
}


class Identifiers(BaseModel):
    """Deterministic Q6 identifiers extracted from the raw user query."""

    language: LanguageCode | None = None
    product_codes: list[str] = Field(default_factory=list)
    board_brands: list[str] = Field(default_factory=list)


class Stage2Tags(BaseModel):
    """Structured routing tags from Stage 2 (Q3-Q5) and deterministic Q6."""

    product_tags: list[ProductTag] = Field(default_factory=list)
    material_tags: list[MaterialTag] = Field(default_factory=list)
    doc_class_tags: list[DocClassTag] = Field(default_factory=list)
    identifiers: Identifiers = Field(default_factory=Identifiers)


def _detect_language(query: str) -> LanguageCode | None:
    """Detect DE/EN/FR/IT using lightweight lexical and diacritic cues."""
    lowered = query.lower()
    words = set(re.findall(r"[a-zàâäçéèêëîïôöùûüöß]+", lowered))
    scores: dict[LanguageCode, int] = {"DE": 0, "EN": 0, "FR": 0, "IT": 0}

    for lang, markers in _LANG_MARKERS.items():
        scores[lang] = sum(1 for marker in markers if marker in words)

    if any(ch in lowered for ch in ("ä", "ö", "ü", "ß")):
        scores["DE"] += 2
    if any(ch in lowered for ch in ("à", "ç", "é", "ê")):
        scores["FR"] += 1
    if "è" in lowered:
        scores["IT"] += 1

    best_lang = max(scores, key=lambda k: scores[k])
    best_score = scores[best_lang]
    if best_score == 0:
        return None
    ties = [lang for lang, score in scores.items() if score == best_score]
    return best_lang if len(ties) == 1 else None


def _strip_dimension_suffix(code: str) -> str:
    """Strip trailing length/dimension suffix like '×300' or 'x100' from a SKU code."""
    return re.sub(r"[×x*]\d+$", "", code.strip())


def extract_identifiers(query: str) -> Identifiers:
    """Extract language, SFS product codes, and board brands deterministically (Q6)."""
    language = _detect_language(query)

    product_codes: list[str] = []
    seen_codes: set[str] = set()
    for match in _SKU_CODE_RE.finditer(query):
        raw_code = match.group(1)
        if raw_code not in seen_codes:
            seen_codes.add(raw_code)
            product_codes.append(raw_code)

    board_brands: list[str] = []
    seen_brands: set[str] = set()
    for brand_name, pattern in _BOARD_BRAND_PATTERNS:
        if pattern.search(query) and brand_name not in seen_brands:
            # Skip standalone parent brand if a more specific composite already matched.
            if any(brand_name in existing for existing in seen_brands):
                continue
            seen_brands.add(brand_name)
            board_brands.append(brand_name)

    return Identifiers(
        language=language,
        product_codes=product_codes,
        board_brands=board_brands,
    )


def normalize_match_token(value: str) -> str:
    """Normalize a SKU code, brand, or filename for substring matching."""
    stripped = _strip_dimension_suffix(value).lower().replace(",", ".")
    return re.sub(r"[\s\-_]+", "", stripped)


def _normalize_search_tokens(identifiers: Identifiers) -> list[str]:
    """Build deduplicated normalized Q6 tokens for per-SKU filename filtering."""
    tokens: list[str] = []
    for raw in [*identifiers.product_codes, *identifiers.board_brands]:
        normalized = normalize_match_token(raw)
        if normalized and normalized not in tokens:
            tokens.append(normalized)
    return tokens


def _resolve_dir_files(
    mapped_path: str,
    tokens: list[str],
) -> list[str]:
    """Resolve matching files under a mapped corpus directory via resources.get_path."""
    corpus_root = Path(get_path(CORPUS_ROOT_ELEMENT))
    target_dir = corpus_root if mapped_path == "." else corpus_root / mapped_path
    if not target_dir.exists() or not target_dir.is_dir():
        return []

    apply_sku_filter = bool(tokens) and mapped_path in PER_SKU_DIRS
    resolved: list[str] = []

    for file_path in sorted(target_dir.rglob("*")):
        if not file_path.is_file() or file_path.name.startswith("."):
            continue
        if apply_sku_filter:
            normalized_name = normalize_match_token(file_path.stem)
            if not any(token in normalized_name for token in tokens):
                continue
        rel_to_corpus = file_path.relative_to(corpus_root).as_posix()
        resolved.append(f"{CORPUS_ROOT_REL}/{rel_to_corpus}")

    return resolved


def resolve_mapped_paths(
    mapped_paths: list[str],
    identifiers: Identifiers | None = None,
    *,
    check_disk: bool = True,
) -> list[str]:
    """Resolve candidate directory paths into repo-root-relative file paths."""
    if not check_disk:
        return []

    tokens = _normalize_search_tokens(identifiers) if identifiers is not None else []
    resolved: list[str] = []
    seen: set[str] = set()

    for mapped_path in mapped_paths:
        for file_rel in _resolve_dir_files(mapped_path, tokens):
            if file_rel not in seen:
                seen.add(file_rel)
                resolved.append(file_rel)

    return resolved


def map_tags_to_resources(
    tags: Stage2Tags,
    *,
    check_disk: bool = True,
) -> tuple[list[str], list[str]]:
    """Map Stage 2 tags + Q6 identifiers to candidate directories and resolved files."""
    candidates: list[str] = []
    seen: set[str] = set()

    def _add(path: str) -> None:
        if path not in seen:
            seen.add(path)
            candidates.append(path)

    for product_tag in tags.product_tags:
        for path in PRODUCT_TAG_PATHS[product_tag]:
            _add(path)

    for material_tag in tags.material_tags:
        for path in MATERIAL_TAG_PATHS[material_tag]:
            _add(path)

    for doc_class_tag in tags.doc_class_tags:
        for path in DOC_CLASS_TAG_PATHS[doc_class_tag]:
            _add(path)

    if not candidates:
        candidates = list(FALLBACK_MAPPED_PATHS)
    elif "Product Sheets" in candidates and any(
        path.startswith("Product Sheets/") for path in candidates
    ):
        candidates = [path for path in candidates if path != "Product Sheets"]

    resolved_files = resolve_mapped_paths(
        candidates,
        tags.identifiers,
        check_disk=check_disk,
    )
    return candidates, resolved_files
