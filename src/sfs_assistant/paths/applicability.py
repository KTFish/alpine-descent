"""Applicability path: one named fastener + one substrate -> the product sheet's Application table (SQL only).

"Kann man DT-S-4,8 in Holz verwenden?" -> the DT-S-4,8 sheet lists structural concrete only. Retrieval kept losing
this to other products' sheets that merely mention DT-S-4,8 as a partner. The answer states what the sheet lists;
for an unlisted substrate it says "not listed" (a fact about the document), never "forbidden".
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..core.types import Claim, Lang, Slots
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .selection import SUB_NAME
from .template import _cite, _row_evidence

# product-sheet substrate cell -> slot substrate
_MAP = (("aerated", "aerated"), ("structural concrete", "concrete"), ("concrete", "concrete"), ("steel", "steel"),
        ("timber", "timber"), ("wood", "timber"))

YES = {
    "de": "Laut Produktdatenblatt ist {p} für {sub} vorgesehen ({det})",
    "en": "According to the product sheet, {p} is intended for {sub} ({det})",
    "fr": "Selon la fiche produit, {p} est prévu pour {sub} ({det})",
    "it": "Secondo la scheda prodotto, {p} è previsto per {sub} ({det})",
}
NO = {
    "de": "Im Produktdatenblatt von {p} {verb} als Untergrund nur {lst} aufgeführt – {sub} ist dort nicht vorgesehen",
    "en": "The {p} product sheet lists only {lst} as substrate – {sub} is not listed there",
    "fr": "La fiche produit {p} ne mentionne comme support que {lst} – {sub} n'y figure pas",
    "it": "La scheda prodotto {p} indica come supporto solo {lst} – {sub} non è previsto",
}
DET = {
    "quality": {"de": "Qualität", "en": "quality", "fr": "qualité", "it": "qualità"},
    "thickness": {"de": "Dicke", "en": "thickness", "fr": "épaisseur", "it": "spessore"},
    "setting_depth": {"de": "Setztiefe", "en": "setting depth", "fr": "profondeur d'ancrage", "it": "profondità di posa"},
}


# only suitability / application-attribute questions; "quante scatole … in magazzino" or "für dicke Schalung"
# (a length request) must not get an applicability answer
_INTENT = re.compile(
    r"verwend|einsetz|nehmen|benutz|geeignet|möglich|ok|okay|geht|hält|halten|setzen in|in (?:holz|beton|porenbeton)|"
    r"use|usable|suitable|possible|into|work|convient|utilis|possible|adatt|usare|utilizz|va bene|"
    r"wie tief|how deep|setztiefe|setting depth|profondeur|profondit|qualität|quality|qualité|qualità|"
    r"dicke|thickness|épaisseur|spessore|mindest|minimum|min|bohr|drill|perç|forat|forar|preforo|punta",
    re.I,
)
_EXTRA = {
    "Pre-drill diameter": {"de": "Bohrdurchmesser", "en": "pre-drill diameter", "fr": "diamètre de pré-perçage",
                           "it": "diametro di preforo"},
    "Depth of pilot hole": {"de": "Bohrlochtiefe", "en": "depth of pilot hole", "fr": "profondeur du trou",
                            "it": "profondità del foro"},
}


_DEEPER = re.compile(r"deeper than (?:the )?(?:actual )?setting depth", re.I)
_DEEPER_T = {"de": "tiefer als die Setztiefe", "en": "deeper than the setting depth",
             "fr": "plus profond que la profondeur d'ancrage", "it": "più profondo della profondità di posa"}


def _slot(cell: str) -> str | None:
    low = (cell or "").lower()
    return next((s for k, s in _MAP if k in low), None)


def _det(r: dict[str, Any], lang: Lang) -> str:
    parts = []
    for col in ("quality", "thickness", "setting_depth"):
        v = (r.get(col) or "").strip()
        if v and v not in ("–", "-"):
            parts.append(f"{DET[col][lang]} {v}")
    try:
        extra = json.loads(r.get("extra") or "{}")
    except ValueError:
        extra = {}
    for k, names in _EXTRA.items():
        v = (extra.get(k) or "").strip()
        if v and v not in ("–", "-"):
            parts.append(f"{names[lang]} {_DEEPER.sub(_DEEPER_T[lang], v)}")
    return "; ".join(parts)


def applicability_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    if sl.substrate not in SUB_NAME or pr.issues or not _INTENT.search(question):
        return None
    fams = {r.family for r in pr.resolved if r.family}
    if len(fams) != 1:
        return None
    fam = next(iter(fams))
    rows = facts.application_rows(fam) if hasattr(facts, "application_rows") else []
    rows = rows or [dict(r) for r in facts._q("SELECT * FROM product_application WHERE family_key=?", (fam,))]
    rows = [r for r in rows if _slot(r["substrate"])]
    if not rows:
        return None
    sub = SUB_NAME[sl.substrate][lang]
    p = rows[0]["family_code"]
    d = Draft(route="template")
    hit = [r for r in rows if _slot(r["substrate"]) == sl.substrate]
    if hit:
        r = hit[0]
        txt = YES[lang].format(p=p, sub=sub, det=_det(r, lang)).replace(" ()", "")
        d.confidence = "Hoch"
        used = [r]
    else:
        names = []
        for r in rows:
            n = SUB_NAME[_slot(r["substrate"]) or "concrete"][lang]
            if n not in names:
                names.append(n)
        txt = NO[lang].format(p=p, lst=", ".join(names), sub=sub, verb="ist" if len(names) == 1 else "sind")
        d.confidence = "Mittel"
        used = rows
    ev = _row_evidence("E1", used[0], "product_application",
                       f"{p} Application: " + "; ".join(f"{r['substrate']} {r.get('quality') or ''} "
                                                         f"{r.get('thickness') or ''} SD {r.get('setting_depth') or ''} {r.get('extra') or ''}"
                                                         for r in used))
    d.evidence.append(ev)
    d.sentences.append(f"{txt} {_cite(ev)}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
