"""Compatibility path: two named products -> the product sheets' "products to combine with" rows (SQL only).

Answers only positively, from a documented row ("FI-R-20 Tülle mit TIA kombinierbar?" -> the TIA-T25-6,3 sheet lists
"FI-R-20n + FI-P-16,0"). No row means nothing is claimed: the caller falls through to retrieval, never to "not
compatible" (a missing row is not proof; see gates/premise.py for the same rule on product existence).
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.types import Claim, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .template import _cite, _row_evidence

ROW = {
    "de": "{a} ist im Produktdatenblatt als Kombinationsprodukt für {b} aufgeführt: {partner}",
    "en": "The {b} product sheet lists {a} as a product to combine with: {partner}",
    "fr": "La fiche produit {b} mentionne {a} parmi les produits à combiner : {partner}",
    "it": "La scheda prodotto {b} elenca {a} tra i prodotti da combinare: {partner}",
}


# another brand, or "instead of": the question is not about the documented pair (SY-149 "Hilti Dübel statt DT-4,8
# mit RP50n" would have been answered "DT-4,8 + RP50n combinable")
_NOT_PAIR = re.compile(r"statt|anstelle|instead|au lieu|invece|al posto|hilti|würth|wuerth|rawl|ejot|fischer|"
                       r"spit\b|etanco|faynot|berner|\bwind|spacing|abstand|calcul|berechn", re.I)


def _variants(r: codes.Resolved) -> set[str]:
    out = {r.key}
    if r.family:
        out.add(r.family)
    return out | {codes.strip_n(v) for v in out}


def compat_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    if _NOT_PAIR.search(question) or pr.issues:
        return None
    res = [r for r in pr.resolved if r.family_known]
    if len(res) < 2:
        return None
    rows: list[dict[str, Any]] = []
    for a in res:
        for b in res:
            if a is b:
                continue
            fa = _variants(a)
            fb = {codes.strip_n(v) for v in _variants(b)}
            for r in facts._q(f"SELECT * FROM combine_with WHERE family_key IN ({','.join('?' * len(fa))})", tuple(fa)):
                pk = codes.strip_n(r["partner_key"] or "")
                # the partner cell may be a combination ("FI-R-20n + FI-P-16,0"): match any of its parts
                parts = {codes.strip_n(p) for p in (r["partner_key"] or "").split("+")} | {pk}
                if any(p == v or p.startswith(v + "X") for p in parts for v in fb):
                    rows.append({**dict(r), "_asked": b.surface})
    if not rows:
        return _matrix_answer(res, lang)
    d = Draft(route="template", confidence="Hoch")
    by_sheet: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        lst = by_sheet.setdefault(r["family_code"], [])
        if r["partner_code"] not in {x["partner_code"] for x in lst} and len(lst) < 3:
            lst.append(r)
    for n, (fam, lst) in enumerate(by_sheet.items(), 1):
        r0 = lst[0]
        partners = "; ".join(x["partner_code"] for x in lst)
        txt = ROW[lang].format(a=r0["_asked"], b=fam, partner=partners)
        ev = _row_evidence(f"E{n}", r0, "combine_with", f"{fam} products to combine with: " + "; ".join(
            f"{x['partner_code']} ({x['partner_type']}). {x['description'] or ''}" for x in lst))
        d.evidence.append(ev)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d


MX_NO = {
    "de": "Nicht dokumentiert: In der System- und Produktübersicht ist {f} nicht mit {c} markiert. {f} ist markiert "
          "mit: {fl}. {c} ist markiert mit: {cl}",
    "en": "Not documented: the System and Product Overview does not mark {f} with {c}. {f} is marked with: {fl}. "
          "{c} is marked with: {cl}",
    "fr": "Non documenté : la vue d'ensemble des systèmes et produits ne marque pas {f} avec {c}. {f} est marqué "
          "avec : {fl}. {c} est marqué avec : {cl}",
    "it": "Non documentato: la panoramica sistemi e prodotti non indica {f} con {c}. {f} è indicato con: {fl}. "
          "{c} è indicato con: {cl}",
}


def _matrix_answer(res: list[codes.Resolved], lang: Lang) -> Draft | None:
    """No sheet row for the pair: the System and Product Overview is a full grid (every fastener row x every
    sleeve/plate column), so an unmarked cell for two products that are both in it is a documented "not marked"
    (SY-087 "IR2-4,8 avec douille RP50n ?", SY-161 "DT-6,3 mit RP50n?"). Positive cells are left to the sheet rows."""
    if len(res) != 2:
        return None
    mx = [dict(r) for r in facts._q("SELECT * FROM system_matrix")]
    if not mx:
        return None

    def comp_parts(r: dict[str, Any]) -> set[str]:
        return {codes.strip_n(x) for x in (r["component_key"] or "").split("+")}

    fast = comp = None
    for a in res:
        va = {codes.strip_n(v) for v in _variants(a)}
        if any(codes.strip_n(r["fastener_key"]) in va for r in mx):
            fast = fast or (a, va)
        elif any(comp_parts(r) & va for r in mx):
            comp = comp or (a, va)
    if not fast or not comp:
        return None
    (fa, fv), (ca, cv) = fast, comp
    on = [r for r in mx if r["recommended"] and codes.strip_n(r["fastener_key"]) in fv]
    if not on or any(comp_parts(r) & cv for r in on):
        return None  # marked together (or the fastener has no marks): not this path's call
    c_on = [r for r in mx if r["recommended"] and comp_parts(r) & cv]
    fl = list(dict.fromkeys(r["component_code"] for r in on))
    cl = list(dict.fromkeys(r["fastener_code"] for r in c_on))
    if not cl:
        return None
    src = facts.source_for(on[0]["doc_id"], on[0]["page"], on[0]["page_pdf"])
    from ..core.types import EvidenceItem

    ev = EvidenceItem(id="E1", kind="row", source=src, table="system_matrix", score=1.0,
                      text=f"{fa.surface} marked: {' | '.join(fl)} || {ca.surface} marked: {' | '.join(cl)}",
                      row=on[0])
    more = ", …" if len(cl) > 6 else ""
    fmore = ", …" if len(fl) > 6 else ""  # loop round 22: 15 partners listed for DT-4,8
    txt = MX_NO[lang].format(f=fa.surface, c=ca.surface, fl=", ".join(fl[:6]) + fmore, cl=", ".join(cl[:6]) + more).replace("….", "…")
    d = Draft(route="template", confidence="Hoch", refusal_category="not_documented")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
