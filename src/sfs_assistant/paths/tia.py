"""TIA combination table: TIA length + sleeve length -> clamping length CL min-max (SQL/page parse only).

The TIA-T25-6,3 product sheet (pp. 2-3) has a "Combination table": per sleeve length one row with CL min/max for
each TIA length (70/90/120/150). The 8B writer misread it (C12 SY-208: "85-110 mm" instead of 160-225 mm, it took
numbers from the wrong row), so the row is parsed here: every row is 9 numbers (sleeve length + 4 min/max pairs).
"""

from __future__ import annotations

import re
from functools import lru_cache

from ..core.types import Claim, EvidenceItem, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft

_TIA_LENGTHS = (70, 90, 120, 150)
_TIA_SIZED = re.compile(r"TIA\W*T25\W*6[,.]3\s*[×xX*]\s*(70|90|120|150)\b", re.I)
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
            if len(nums) % 9:
                continue  # unexpected layout: no rows rather than shifted rows
            for i in range(0, len(nums), 9):
                s, *v = nums[i:i + 9]
                pairs = tuple((v[k], v[k + 1]) for k in range(0, 8, 2))
                if all(a <= b for a, b in pairs):
                    out.append((m.group(1), s, pairs, r["doc_id"], r["page_pdf"]))
    return tuple(out)


def tia_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    mt = _TIA_SIZED.search(question)
    ms = _SLEEVE.search(question)
    if not mt or not ms:
        return None
    L = int(mt.group(1))
    s = int(next(g for g in ms.groups() if g))
    rows = [r for r in _table() if r[1] == s]
    if not rows:
        return None
    st, _, pairs, doc_id, page = rows[0]
    a, b = pairs[_TIA_LENGTHS.index(L)]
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
