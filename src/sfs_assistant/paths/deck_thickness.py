"""Steel deck sheet thickness: "Welche Schraube nehm ich für Trapezblech 0,5 mm?" listed all 11 steel-deck fasteners
of the system overview (fresh questions, 5 Dec), but the product sheets give a minimum deck thickness per fastener
(0.5 mm only for BS-S-6,1; 0.6-1.5 mm for the others). Filters product_application (Steel) by that minimum and names
the fasteners left out. SQL only; Sika private-label sheets excluded.
"""

from __future__ import annotations

import re

from ..core.types import Claim, Lang
from ..retrieval import facts
from .base import Draft
from .template import _cite, _row_evidence

_DECK = re.compile(r"trapez|stahlblech|stahlprofil|blech|steel deck|steel sheet|deck|tôle|bac acier|lamiera|grecata", re.I)
_THICK = re.compile(r"(?<![\d.,])([0-2][.,]\d{1,2})\s*mm", re.I)
_MIN = re.compile(r"min\.?\s*(\d+(?:[.,]\d+)?)\s*mm", re.I)

T_OK = {
    "de": "Für Stahltrapezblech {t} mm erlauben laut Produktdatenblättern (Mindestblechdicke): {lst}",
    "en": "For a {t} mm steel deck, the product sheets allow (minimum deck thickness): {lst}",
    "fr": "Pour un bac acier de {t} mm, les fiches produit autorisent (épaisseur minimale) : {lst}",
    "it": "Per lamiera grecata da {t} mm le schede prodotto ammettono (spessore minimo): {lst}",
}
T_NO = {
    "de": "Mehr Blechdicke verlangen: {lst}",
    "en": "These need a thicker deck: {lst}",
    "fr": "Exigent une tôle plus épaisse : {lst}",
    "it": "Richiedono una lamiera più spessa: {lst}",
}
T_NONE = {
    "de": "Für Stahltrapezblech {t} mm ist in den Produktdatenblättern kein Befestiger freigegeben; die geringste "
    "dokumentierte Mindestblechdicke ist {m} mm ({lst})",
    "en": "No fastener is documented for a {t} mm steel deck; the lowest documented minimum deck thickness is {m} mm "
    "({lst})",
    "fr": "Aucune fixation n'est documentée pour un bac acier de {t} mm ; l'épaisseur minimale documentée la plus "
    "faible est {m} mm ({lst})",
    "it": "Nessun fissaggio è documentato per lamiera da {t} mm; lo spessore minimo documentato più basso è {m} mm "
    "({lst})",
}


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _fmt(x: float, lang: Lang) -> str:
    s = f"{x:g}"
    return s if lang == "en" else s.replace(".", ",")


def deck_thickness_answer(question: str, lang: Lang) -> Draft | None:
    if not _DECK.search(question):
        return None
    ts = [_num(m.group(1)) for m in _THICK.finditer(question)]
    ts = [t for t in ts if 0.2 <= t <= 2.0]
    if len(ts) != 1:
        return None
    t = ts[0]
    rows = [dict(r) for r in facts._q(
        "SELECT a.*, d.title FROM product_application a JOIN docs d ON d.doc_id = a.doc_id "
        "WHERE a.substrate = 'Steel' AND d.title NOT LIKE '%Sarnafast%' ORDER BY a.family_code")]
    ok, no = [], []
    for r in rows:
        m = _MIN.search(r.get("thickness") or "")
        if not m:
            return None  # a sheet without a readable minimum: do not filter on a guess
        r["_min"] = _num(m.group(1))
        (ok if r["_min"] <= t + 1e-9 else no).append(r)
    if not rows:
        return None
    d = Draft(route="template", confidence="Hoch")
    d.notes.append("no_buildup_question")

    cites: list[str] = []

    def item(r: dict) -> str:
        ev = _row_evidence(f"E{len(d.evidence) + 1}", r, "product_application",
                           f"{r['family_code']} steel deck thickness: {r['thickness']}")
        d.evidence.append(ev)
        cites.append(_cite(ev))
        return f"{r['family_code']} (min. {_fmt(r['_min'], lang)} mm)"  # claim text without citations (whitelist)

    if ok:
        txt = T_OK[lang].format(t=_fmt(t, lang), lst="; ".join(item(r) for r in ok))
        d.sentences.append(f"{txt} {' '.join(dict.fromkeys(cites))}.")
        d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence],
                              quote=" | ".join(e.text for e in d.evidence)))
        n0 = len(d.evidence)
        lst = ", ".join(f"{r['family_code']} ({_fmt(r['_min'], lang)} mm)" for r in no)
        if no:
            d.sentences.append(T_NO[lang].format(lst=lst) + ".")
            for r in no:
                d.evidence.append(_row_evidence(f"E{len(d.evidence) + 1}", r, "product_application",
                                                f"{r['family_code']} steel deck thickness: {r['thickness']}"))
            d.claims.append(Claim(text=T_NO[lang].format(lst=lst), evidence_ids=[e.id for e in d.evidence[n0:]],
                                  quote=" | ".join(e.text for e in d.evidence[n0:])))
    else:
        lo = min(r["_min"] for r in no)
        best = [r for r in no if r["_min"] == lo]
        txt = T_NONE[lang].format(t=_fmt(t, lang), m=_fmt(lo, lang), lst=", ".join(item(r) for r in best))
        d.sentences.append(f"{txt} {' '.join(dict.fromkeys(cites))}.")
        d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence],
                              quote=" | ".join(e.text for e in d.evidence)))
        d.refusal_category = "not_documented"
    return d
