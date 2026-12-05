"""Product-code normalisation and extraction.

Users and documents write the same product many ways:
    BS-6,1×300  ==  BS-6.1x300  ==  bs 6,1 x 300  ==  BS 6.1 X 300
    IF/IG-C-82×40 == IF_IG-C-82x40 == IF-IG-C-82x40
    KTL82x40 == KTL-82×40
One canonical *key* (no separators, upper case, decimal comma, X for ×) makes them equal.

`key()`      -> canonical comparison key, e.g. "BS6,1X300"
`split()`    -> (family_key, length) e.g. ("BS6,1", 300)
`CodeIndex`  -> vocabulary of known codes/families built from the fact tables; resolves free text.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

_SPACES = re.compile(r"[\s   ]+")
_DEC_DOT = re.compile(r"(?<=\d)[._](?=\d)")
_TIMES = re.compile(r"(?<=[\d)])\s*[x×X\*]\s*(?=\d)")
_SEP = re.compile(r"[\s\-/_]+")


def clean(text: str) -> str:
    """Unicode-normalise and collapse odd spaces, keep human-readable form."""
    t = unicodedata.normalize("NFKC", text)
    return _SPACES.sub(" ", t).strip()


def key(code: str) -> str:
    """Canonical comparison key for a product code (separators removed, decimal comma, X for ×)."""
    t = clean(code).upper()
    t = _DEC_DOT.sub(",", t)
    t = _TIMES.sub("X", t)
    t = t.replace("×", "X")
    t = _SEP.sub("", t)
    t = t.replace("(", "").replace(")", "")
    return t


_LEN_TAIL = re.compile(r"^(?P<fam>.*\d(?:,\d+)?)X(?P<len>\d{2,4})(?P<suf>N?)$")


def split(code_key: str) -> tuple[str, int | None]:
    """Split a canonical key into (family_key, length_mm). 'BS6,1X300' -> ('BS6,1', 300).

    Only splits when the family part ends with a diameter-like number (e.g. 6,1 / 4,8 / 20); dimension codes
    such as 'IRD82X40' are plates (82×40 mm), so they split too and callers decide via the vocabulary.
    """
    m = _LEN_TAIL.match(code_key)
    if not m:
        return code_key, None
    fam = m.group("fam") + m.group("suf")
    return fam, int(m.group("len"))


def strip_n(code_key: str) -> str:
    """'FIR20X70N' -> 'FIR20X70' and 'RP50N' -> 'RP50' (the n-suffix marks a newer sleeve generation)."""
    return code_key[:-1] if code_key.endswith("N") and len(code_key) > 2 and code_key[-2].isdigit() else code_key


# Broad candidate pattern for product-code-like tokens in free text.
# Letters (1–6) then hyphen/slash segments with letters/digits, optional ×length and optional n suffix.
_CAND = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:[A-Za-z]{1,6}\d{0,3}(?:\s?[-/_]\s?[A-Za-z0-9]{1,6}(?:[.,]\d{1,2})?){0,4}"
    r"(?:\s?[-/_]?\s?\d{1,3}(?:[.,]\d{1,2})?)?"
    r"(?:\s?[x×X\*]\s?\d{2,4})?n?)"
    r"(?![A-Za-z0-9])"
)
MAT_NO = re.compile(r"(?<!\d)(\d{6,7})(?!\d)")


def candidates(text: str) -> list[str]:
    """Raw code-like substrings (unvalidated). Must contain a digit and a letter."""
    out = []
    for m in _CAND.finditer(clean(text)):
        s = m.group(0).strip(" -/_")
        if re.search(r"\d", s) and re.search(r"[A-Za-z]", s) and len(s) >= 3:
            out.append(s)
    return out


@dataclass
class Resolved:
    surface: str  # as written by the user
    key: str  # canonical full key (may not exist in vocabulary)
    family: str | None  # canonical family key if known
    length: int | None
    exists: bool  # full code is a known product code
    family_known: bool


@dataclass
class CodeIndex:
    """Vocabulary of known codes and families. Built from the product tables at startup."""

    codes: dict[str, str] = field(default_factory=dict)  # key -> display code
    families: dict[str, str] = field(default_factory=dict)  # family key -> display family

    def add(self, code: str, family: str | None = None) -> None:
        k = key(code)
        self.codes.setdefault(k, clean(code))
        fam = family or code
        fk, _len = split(key(fam))
        if family is None:
            fk, _len = split(k)
        self.families.setdefault(fk, clean(family) if family else fk)
        self.families.setdefault(strip_n(fk), self.families[fk])

    def extend(self, codes: Iterable[tuple[str, str | None]]) -> None:
        for c, f in codes:
            self.add(c, f)

    def resolve(self, text: str) -> list[Resolved]:
        """Find known product codes/families mentioned in text. Longest match wins; unknown codes that
        look like a known family + length are reported with exists=False (premise check)."""
        found: dict[str, Resolved] = {}
        for surf in candidates(text):
            # try progressively shorter prefixes of the candidate (handles trailing words glued by regex)
            toks = surf
            k = key(toks)
            # the user often omits the n-suffix ("FI-R-20 x 230" means FI-R-20×230n)
            variants = [k, strip_n(k), k + "N"]
            hit = next((v for v in variants if v in self.codes), None)
            if hit:
                fam, ln = split(hit)
                found[hit] = Resolved(surf, hit, fam if fam in self.families else None, ln, True, fam in self.families)
                continue
            fam, ln = split(k)
            fam_hit = next((f for f in (fam, strip_n(fam)) if f in self.families), None)
            if fam_hit:
                found.setdefault(k, Resolved(surf, k, fam_hit, ln, False, True))
                continue
            if k in self.families or strip_n(k) in self.families:
                fk = k if k in self.families else strip_n(k)
                found.setdefault(fk, Resolved(surf, fk, fk, None, False, True))
        return list(found.values())


def mat_nos(text: str) -> list[str]:
    return MAT_NO.findall(text)


@dataclass(frozen=True)
class CodeMatch:
    status: Literal["exact", "candidates", "none"]
    codes: tuple[str, ...] = ()
    length: int | None = None


def display_code(value: str) -> str:
    """Preserve the source spelling while standardizing decimal and dimension separators."""
    return _TIMES.sub("×", _DEC_DOT.sub(",", clean(value)).replace("_", " "))


def _mention_pattern(value: str) -> str:
    groups = re.findall(r"[A-Z]+|\d+|[^A-Z\d]", value)
    tokens = [
        r"[.,_]"
        if part == ","
        else r"[x×*]"
        if part == "X"
        else (r"[\s\-/_]*".join(map(re.escape, part)) if part.isalpha() else re.escape(part))
        for part in groups
    ]
    return r"[\s\-/_]*".join(tokens)


class CodeMatcher:
    """Exact SFS query and citation matching, preserving generation suffixes."""

    def __init__(self, codes: Iterable[str], aliases: Iterable[tuple[str, str]] = ()) -> None:
        self.vocabulary = CodeIndex()
        self.vocabulary.extend((code, code) for code in codes)
        self.aliases: dict[str, set[str]] = {}
        for alias, code in aliases:
            self.aliases.setdefault(key(alias), set()).add(code)
        known = self.vocabulary.codes.keys() | self.aliases.keys()
        alternatives = "|".join(_mention_pattern(item) for item in sorted(known - {""}, key=lambda x: (-len(x), x)))
        self.mentions_pattern = (
            re.compile(rf"(?<!\w)(?:{alternatives})(?!\w|[.,_]\d|\s*[x×*]\s*\d)", re.I) if alternatives else None
        )

    def match_code(self, text: str) -> CodeMatch:
        code_key = key(text)
        if direct := self.vocabulary.codes.get(code_key):
            return CodeMatch("exact", (direct,))
        if aliases := self.aliases.get(code_key):
            return CodeMatch("exact" if len(aliases) == 1 else "candidates", tuple(sorted(aliases)))
        family, length = split(code_key)
        if length is not None and (product := self.vocabulary.codes.get(family)):
            return CodeMatch("exact", (product,), length)
        possibilities = tuple(
            sorted(value for candidate, value in self.vocabulary.codes.items() if candidate.startswith(code_key + ","))
        )
        return (
            CodeMatch("candidates", possibilities)
            if re.search(r"\d$", code_key) and possibilities
            else CodeMatch("none")
        )

    def mentioned(self, text: str) -> tuple[str, ...]:
        hits: set[str] = set()
        if self.mentions_pattern is not None:
            for surface in self.mentions_pattern.findall(clean(text)):
                matched = self.match_code(surface)
                if matched.status == "exact":
                    hits.update(matched.codes)
        for surface in candidates(text):
            family, length = split(key(surface))
            if length is not None:
                match = self.match_code(surface)
                if match.status == "exact" and (match.length is None or family in self.vocabulary.codes):
                    hits.update(match.codes)
        return tuple(sorted(hits))
