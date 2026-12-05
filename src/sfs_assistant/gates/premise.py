"""G2: premise check against the fact tables.

Claims "does not exist" only when (a) the product family's table parsed and passed all validators and
(b) the canonical code appears on no indexed page. Otherwise it reports "not found" (lower confidence).
Also surfaces supersession notes (renamed / pruned / replaced products).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from ..core import codes
from ..retrieval import facts


@dataclass
class PremiseIssue:
    surface: str
    code_key: str
    family_key: str | None
    length: int | None
    kind: str  # 'nonexistent' | 'not_found'
    family_rows: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PremiseResult:
    resolved: list[codes.Resolved]
    issues: list[PremiseIssue]
    supersessions: list[dict[str, Any]]

    @property
    def has_nonexistent(self) -> bool:
        return any(i.kind == "nonexistent" for i in self.issues)


# "RP50n Tülle in 200 mm Länge" (bench PQ-027): the product noun may sit between the code and its length
_NOUN = r"(?:\s+(?:tülle|tuelle|hülse|sleeve|douille|boccola|schraube|screw|befestiger|fastener|vis|vite|niete|rivet))?"
# "TPR-6,3 en 300 mm ?", "BS-6,1 in 300 mm": a family code followed by a length in mm is a length request, unless
# the number is a build-up / insulation thickness ("FI-R-20 für 160 mm Aufbau")
_LEN_AFTER = r"{fam}" + _NOUN + r"\s*(?:en|in|à|a|mit|with|de|di|da|von|of|,|:)?\s*(\d{{2,3}})\s*mm" + (
    r"(?!\s*(?:[\w']+\s+){{0,2}}?(?:aufbau|dachaufbau|build|dämm|insulation|isol|épaisseur|spessore|klemm|cl\b|"
    r"stärke|dicke|thick|"
    # a substrate thickness, not a screw length ("DT-4,8 in 50 mm Betondecke ok?", loop round 11)
    r"beton|decke|holz|schalung|brett|blech|platte|board|panel|slab|concrete|timber|wood|plank|deck|sheet|"
    r"dalle|béton|bois|planche|tôle|soletta|calcestruzzo|legno|tavol|lamiera))"
)


# "RP50x120n gibts auch in 130?", "BS-6,1 also in 95 mm?", "existe aussi en 300 ?": another length of the product
# (loop round 8: the 120 row was answered, the asked 130 ignored)
# "La DT-S-4,8 esiste da 76 mm?" (fresh v2: answered "up to 89 mm" instead of "76 not listed")
_ALSO_LEN = r"{fam}" + r"\D{{0,25}}?\b(?:auch|also|aussi|anche|esiste|existe(?:-t-(?:il|elle))?|disponibile|erhältlich)\s+(?:in|en|a|als|as|da|de|di|mit|with)?\s*(\d{{2,3}})(?![\d,.]\d)\s*(?:mm)?"


# "FI-R-20n Länge 120 Materialnummer?" (unit optional after a length word; loop round 33 listed the whole range)
_LEN_WORD = r"{fam}" + r"\s*,?\s*(?:in\s+(?:der\s+)?)?(?:länge|length|longueur|lunghezza|L\s*=)\s*(?:von|of|de|di|=|:)?\s*(\d{{2,3}})(?![\d,.]\d)"


def _with_loose_length(question: str, ci: codes.CodeIndex, r: codes.Resolved) -> codes.Resolved:
    if not r.family:
        return r
    m = re.search(_ALSO_LEN.format(fam=re.escape(r.surface)), question, re.I)
    if m and r.length is not None and int(m.group(1)) != r.length:
        # drop the written size: "RP50x120n" -> "RP50n" (the n suffix is kept for the display)
        sized = re.match(r"(.*?)\s*[×xX*]\s*\d{2,3}\s*(n?)$", r.surface, re.I)
        base = (sized.group(1) + sized.group(2)) if sized else r.surface
        r = replace(r, surface=base, key=r.family, length=None)
    if r.length is not None:
        return r
    m = m or re.search(_LEN_AFTER.format(fam=re.escape(r.surface)), question, re.I) or re.search(
        _LEN_WORD.format(fam=re.escape(r.surface)), question, re.I)
    if not m:
        return r
    ln = int(m.group(1))
    k = f"{r.family}X{ln}"
    # the n suffix of new sleeves goes after the length: family RP50N + 150 -> RP50X150N (not RP50NX150; that made
    # "RP50n in 150?" a "not listed" answer although the sheet lists RP50×150n)
    kn = f"{codes.strip_n(r.family)}X{ln}N"
    hit = next((v for v in (k, codes.strip_n(k), k + "N", kn) if v in ci.codes), None)
    # the surface carries the asked length, so answers say "R50-LN×240 is not listed", not "R50-LN is not listed"
    return replace(r, surface=f"{r.surface}×{ln}", key=hit or k, length=ln, exists=hit is not None)


def check(question: str) -> PremiseResult:
    ci = facts.code_index()
    resolved = [_with_loose_length(question, ci, r) for r in ci.resolve(question)]
    issues: list[PremiseIssue] = []
    sups: list[dict[str, Any]] = []
    for r in resolved:
        sups += facts.supersession_for(r.key)
        if r.family and r.family != r.key:
            sups += facts.supersession_for(r.family)
        if r.exists or r.length is None or not r.family_known or r.family is None:
            continue
        fam_rows = facts.range_rows(r.family)
        if not fam_rows:
            continue
        if facts.family_validated(r.family) and not facts.code_on_any_page(r.key):
            issues.append(PremiseIssue(r.surface, r.key, r.family, r.length, "nonexistent", fam_rows))
        else:
            issues.append(PremiseIssue(r.surface, r.key, r.family, r.length, "not_found", fam_rows))
    # dedupe supersession rows
    seen: set[Any] = set()
    uniq = []
    for s in sups:
        if s["id"] not in seen:
            seen.add(s["id"])
            uniq.append(s)
    return PremiseResult(resolved, issues, uniq)
