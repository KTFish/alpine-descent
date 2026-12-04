"""Unknown size variant of a known family: "BS-5,5 for timber?" -> not in the SFS documents + the documented sizes.

Loop round 9: "BS-5,5" resolved to nothing (no such family), so the answer was a bare refusal plus "which product?".
Typical trap: a plausible code with a diameter SFS does not make. The answer names the documented siblings, each
cited to its own product sheet, and claims nothing about the asked code beyond "not in the documents".
Safety: never fires when the asked code occurs on any indexed page (it may exist outside the parsed tables).
"""

from __future__ import annotations

import re

from ..core import codes
from ..core.types import Claim, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .template import _cite, _row_evidence

# "BS-5,5", "DT-5,0", "BS-S-5,5": letters (one optional letter group) + a diameter with a decimal
_CODE = re.compile(r"(?<![\w-])([A-Z]{1,4}(?:-[A-Z]{1,2})?)-(\d{1,2}[,.]\d)(?![\d,.]?\d)")

T = {
    "de": "{asked} ist in den SFS-Unterlagen nicht aufgeführt. Dokumentiert sind: {lst}",
    "en": "{asked} is not listed in the SFS documents. Documented are: {lst}",
    "fr": "{asked} ne figure pas dans la documentation SFS. Sont documentés : {lst}",
    "it": "{asked} non è presente nella documentazione SFS. Sono documentati: {lst}",
}


def unknown_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    ci = facts.code_index()
    surfaces = {codes.key(r.surface) for r in pr.resolved}
    for m in _CODE.finditer(question):
        prefix, dia = m.group(1), m.group(2).replace(".", ",")
        asked = f"{prefix}-{dia}"
        k = codes.key(asked)
        if k in ci.families or k in ci.codes or k in surfaces or any(s.startswith(k) for s in surfaces):
            continue
        if facts.code_on_any_page(k):
            continue  # mentioned somewhere: the parsed tables are incomplete, do not claim absence
        sib = sorted(
            (fk, disp) for fk, disp in ci.families.items()
            if re.fullmatch(re.escape(prefix) + r"-\d{1,2},\d", disp)
        )
        if not sib:
            continue
        d = Draft(route="template", confidence="Hoch", refusal_category="not_documented")
        parts, names = [], []
        for fk, disp in sib[:4]:
            rows = facts.range_rows(fk)
            if not rows:
                continue
            ev = _row_evidence(f"E{len(d.evidence) + 1}", rows[0], "product_range", f"{disp} product range: {rows[0]['product_code']}")
            d.evidence.append(ev)
            parts.append(f"{disp} {_cite(ev)}")
            names.append(disp)
        if not names:
            continue
        d.sentences.append(T[lang].format(asked=asked, lst="; ".join(parts)) + ".")
        d.claims.append(Claim(text=T[lang].format(asked=asked, lst=", ".join(names)),
                              evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
        return d
    return None
