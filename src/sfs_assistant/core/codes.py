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

_SPACES = re.compile(r"[\s   ]+")
_DEC_DOT = re.compile(r"(?<=\d)\.(?=\d)")
_TIMES = re.compile(r"(?<=[\d)])\s*[x×X\*]\s*(?=\d)")
_SEP = re.compile(r"[\s\-/_]+")


def clean(text: str) -> str:
    """Unicode-normalise and collapse odd spaces, keep human-readable form."""
    t = unicodedata.normalize("NFKC", text)
    t = t.replace("×", "×")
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
    r"(?<![^\W_])"  # no letter of any script before ("für 50 mm" gave the code "r 50", loop round 71)
    r"(?:[A-Za-z]{1,6}\d{0,3}(?:\s?[-/_]\s?[A-Za-z0-9]{1,6}(?:[.,]\d{1,2})?){0,4}"
    r"(?:\s?[-/_]?\s?\d{1,3}(?:[.,]\d{1,2})?)?"
    r"(?:\s?[x×X\*]\s?\d{2,4})?n?)"
    r"(?![A-Za-z0-9])"
)
MAT_NO = re.compile(r"(?<!\d)(\d{6,7})(?!\d)")
_VARIANTS = {"B", "P", "SP"}  # variant letters printed after a length in the range tables (case as printed)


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
        text = self._length_words(text)
        for surf in candidates(text):
            # "BS-6,1 300 mm": a space before the length reads as one number ("BS6,1300"); a code whose family ends in
            # a diameter + space + 2-4 digits is family × length (product bench: "BS-6,1 300 mm Materialnummer?" refused)
            m_sp = re.fullmatch(r"(.*\d(?:,\d+)?)\s+(\d{2,4})", surf)
            if m_sp and split(key(f"{m_sp.group(1)}x{m_sp.group(2)}"))[0] in self.families:
                surf = f"{m_sp.group(1)}×{m_sp.group(2)}"
            # a variant letter after the length ("BS-4.8×50-B") is its own row with its own material no. and PU; the
            # candidate regex stops before "-B", so the plain ×50 row was answered (108-case set, D20). Kept only when
            # that exact variant is a known code.
            sv = re.search(re.escape(surf) + r"\s?-\s?([A-Za-z]{1,2})(?![A-Za-z0-9])", clean(text))
            if sv and key(f"{surf}{sv.group(1)}") in self.codes:
                surf = f"{surf}-{sv.group(1)}"
            elif sv and sv.group(1) in _VARIANTS and key(surf) in self.codes:
                # an existing code with a variant letter that does not exist ("BS-6,1×60-B"): not the plain row's
                # number but the premise check's "not documented"
                vk = key(f"{surf}{sv.group(1)}")
                fam, ln = split(key(surf))
                found.setdefault(vk, Resolved(f"{surf}-{sv.group(1)}", vk, fam if fam in self.families else None, ln,
                                              False, fam in self.families))
                continue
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
                continue
            fk = self.unique_family(surf)
            if fk:
                found.setdefault(fk, Resolved(surf, fk, fk, None, False, True))
        # bare upper-case family names without a digit ("TIA in Ziegel?", "FI-R-20 Tülle mit TIA?")
        # not a letter group glued to a code by "/" ("IF/IG-C-82x40" also resolved "IF" -> IF-70×70, 5 Dec)
        for m in re.finditer(r"(?<![\w/-])[A-Z]{2,4}(?![\w/-])", text):
            fk = self.unique_family(m.group(0))
            if fk and not any(r.family == fk or r.key.startswith(fk) for r in found.values()):
                found[fk] = Resolved(m.group(0), fk, fk, None, False, True)
        return list(found.values())

    # "RP75 Tülle in 380", "RP75 sleeve length 380": a family, an optional product word, then "in" / a length word and a
    # number. Read as family×length so the premise check runs (config C answered SY-091 from retrieval, 5 Dec).
    _LEN_WORDS = re.compile(
        r"(?<![\w-])([A-Za-z]{1,6}-?\d{1,3}(?:[.,]\d{1,2})?n?)"
        r"((?:\s+(?:Tülle|Tüllen|Hülse|sleeve|sleeves|douille|douilles|bussola|bussole))?"
        r"\s+(?:in|in der Länge|Länge|length|of length|longueur|lunghezza|L\s?=?)\s*)(\d{2,4})(?![\d,.×xX%°])"
    )

    def _length_words(self, text: str) -> str:
        def sub(m: re.Match[str]) -> str:
            fam = split(key(f"{m.group(1)}x{m.group(3)}"))[0]
            return f"{m.group(1)}×{m.group(3)}{m.group(2).rstrip()} " if fam in self.families or strip_n(fam) in self.families else m.group(0)
        return self._LEN_WORDS.sub(sub, clean(text))

    def unique_family(self, surface: str) -> str | None:
        """The one family whose display code starts with '<surface>-' (TIA -> TIA-T25-6,3, TI-T25 -> TI-T25-6,3);
        None when no family or several match (BS, DT, TPR stay unresolved: the user has to say which)."""
        s = clean(surface).upper()
        hits = {strip_n(fk) for fk, disp in self.families.items() if disp.upper().startswith(s + "-")}
        hits = {h for h in hits if h in self.families}
        return next(iter(hits)) if len(hits) == 1 else None


def mat_nos(text: str) -> list[str]:
    return MAT_NO.findall(text)
