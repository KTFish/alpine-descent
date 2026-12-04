"""TIA combination table: TIA length + sleeve length -> clamping length CL min-max (SQL/page parse only).

The TIA product sheet has a "Combination table": per sleeve length one row with CL min/max for each TIA length.
The 8B writer misread it (C12 SY-208: it took the numbers of a neighbouring row), so the row is parsed here: every
row is the sleeve length + one min/max pair per TIA length (the lengths come from the product range table).
"""

from __future__ import annotations

import re
from functools import lru_cache

from ..core.types import Claim, EvidenceItem, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .guards import foreign

_TIA_SIZED = re.compile(r"TIA\W*T25\W*6[,.]3\s*[×xX*]\s*(\d{2,3})\b", re.I)


@lru_cache(maxsize=1)
def _tia_lengths() -> tuple[int, ...]:
    """The TIA lengths in the column order of the combination table (ascending, from the product range table)."""
    rows = facts._q("SELECT DISTINCT length_mm FROM product_range WHERE family_key LIKE 'TIAT25%' AND valid=1 "
                    "AND length_mm IS NOT NULL ORDER BY length_mm")
    return tuple(int(r["length_mm"]) for r in rows)
# "RP50 150 mm sleeve", "RP50x150n", "Tülle 150 mm", "sleeve length 150", "douille de 150"
_SLEEVE = re.compile(
    r"RP(?:50|75)n?\s*[×xX*]\s*(\d{2,3})"
    r"|RP(?:50|75)n?\s+(\d{2,3})\s*(?:mm)?"
    r"|(?<![×xX*\d])(?<![×xX*]\s)(\d{2,3})\s*(?:mm)?\s*(?:er\s*)?(?:sleeve|tülle|tuelle|douille|boccola|hülse)"
    r"|(?:sleeve|tülle|tuelle|douille|boccola|hülse)\D{0,20}?(\d{2,3})\s*mm",
    re.I,
)

T = {
    "de": "TIA-T25-6,3×{L} mit Tülle {st} Länge {s} mm: Klemmlänge CL {a}–{b} mm",
    "en": "TIA-T25-6,3×{L} with sleeve {st}, sleeve length {s} mm: clamping length CL {a}–{b} mm",
    "fr": "TIA-T25-6,3×{L} avec douille {st} de longueur {s} mm : longueur de serrage CL {a}–{b} mm",
    "it": "TIA-T25-6,3×{L} con boccola {st} lunghezza {s} mm: lunghezza di serraggio CL {a}–{b} mm",
}


@lru_cache(maxsize=1)
def _table() -> tuple[tuple[str, int, tuple[tuple[int, int], ...], str, int], ...]:
    """Rows (sleeve type, sleeve length, ((min, max) per TIA length), doc_id, page_pdf) from the sheet's pages."""
    out = []
    for r in facts._q(
        "SELECT doc_id, page_pdf, text FROM pages WHERE header LIKE 'Product Sheet TIA-T25-6,3%' "
        "AND text LIKE '%Combination table%' ORDER BY page_pdf"
    ):
        text = r["text"]
        # the rows follow the sleeve type label; tokens are one per line
        for m in re.finditer(r"(RP50n(?:, RP75n)?)\s*\n(.*?)(?=\n[A-Za-z•]|\Z)", text, re.S):
            nums = [int(x) for x in re.findall(r"^\s*(\d{2,3})\s*$", m.group(2), re.M)]
            w = 1 + 2 * len(_tia_lengths())
            if w < 3 or len(nums) % w:
                continue  # unexpected layout: no rows rather than shifted rows
            for i in range(0, len(nums), w):
                s, *v = nums[i:i + w]
                pairs = tuple((v[k], v[k + 1]) for k in range(0, w - 1, 2))
                if all(a <= b for a, b in pairs):
                    out.append((m.group(1), s, pairs, r["doc_id"], r["page_pdf"]))
    return tuple(out)


def tia_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    mt = _TIA_SIZED.search(question)
    ms = _SLEEVE.search(question)
    if not mt or not ms or foreign(question):
        return None
    L = int(mt.group(1))
    if L not in _tia_lengths():
        return None  # a TIA length that does not exist: the premise check answers that
    s = int(next(g for g in ms.groups() if g))
    rows = [r for r in _table() if r[1] == s]
    if not rows:
        return None
    st, _, pairs, doc_id, page = rows[0]
    a, b = pairs[_tia_lengths().index(L)]
    src = facts.source_for(doc_id, page, page)
    ev = EvidenceItem(
        id="E1", kind="row", source=src, table="tia_combination", score=1.0,
        text=f"TIA-T25-6,3 Combination table: sleeve {st} length {s} mm: TIA-T25-6,3×{L} clamping length CL min. {a} "
             f"max. {b} mm",
        row={"doc_id": doc_id, "page_pdf": page},
    )
    txt = T[lang].format(L=L, st=st.replace(", ", "/"), s=s, a=a, b=b)
    d = Draft(route="template", confidence="Hoch")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
