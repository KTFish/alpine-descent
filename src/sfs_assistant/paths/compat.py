"""Compatibility path: two named products -> the product sheets' "products to combine with" rows (SQL only).

Answers only positively, from a documented row ("FI-R-20 Tülle mit TIA kombinierbar?" -> the TIA-T25-6,3 sheet lists
"FI-R-20n + FI-P-16,0"). No row means nothing is claimed: the caller falls through to retrieval, never to "not
compatible" (a missing row is not proof; see gates/premise.py for the same rule on product existence).
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.types import Claim, Lang, Slots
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


# "Welche Teller passen zur IR2-4,8?" (one product, no build-up) got the sizing clarify (loop round 26): the product
# sheet's "products to combine with" rows, else the System and Product Overview marks, of the asked kind
_PLATE_W = re.compile(r"teller|scheibe|stress plate|\bplates?\b|washer|plaquette|rondelle|piastr|rondell", re.I)
_SLEEVE_W = re.compile(r"tülle|sleeve|douille|boccol|hülse", re.I)
_WHICH_GOES = re.compile(r"(?:welche|which|what|quel|quale)\w*\b.{0,40}(?:pass|fit|go(?:es)? with|combin|kombin|"
                         r"\bzu[rm]?\b|\bwith\b|avec|\bcon\b|abbin|va\b|vont|vanno|gehör)"
                         # "Teller für BS-4,8x140 auf Stahl 120 mm?" (loop round 89 got an RAG thread-length answer)
                         r"|^\W*(?:teller|lastverteilteller|tülle\w*|sleeves?|stress plates?|plates?|plaquettes?|douilles?|"
                         r"piastr[ae]|boccol[ae])\s+(?:für|zu[rm]?|for|pour|per)\b"
                         # "Quale piastra per IR2-4,8?" (loop round 95 asked for substrate and build-up)
                         r"|\b(?:welche\w*|which|what|quel\w*|quale)\s+(?:teller|lastverteilteller|tülle\w*|sleeves?|"
                         r"stress plates?|plates?|plaquettes?|douilles?|piastr[ae]|boccol[ae])\s+(?:für|zu[rm]?|for|pour|"
                         r"per)\b", re.I)
PARTNERS = {
    "de": "{p} ist kombinierbar mit: {lst}",
    "en": "{p} can be combined with: {lst}",
    "fr": "{p} se combine avec : {lst}",
    "it": "{p} si combina con: {lst}",
}
_SUB_MX = {"steel": "steel", "timber": "timber", "concrete": "concrete", "aerated": "aerated"}

NO_KIND = {
    "de": "Nicht dokumentiert: Im Produktdatenblatt von {p} ist keine {k} aufgeführt; dort genannte Kombinationsprodukte: {lst}",
    "en": "Not documented: the product sheet of {p} lists no {k}; the products it lists to combine with: {lst}",
    "fr": "Non documenté : la fiche produit de {p} ne mentionne aucune {k} ; produits à combiner indiqués : {lst}",
    "it": "Non documentato: la scheda prodotto di {p} non indica alcuna {k}; prodotti da combinare indicati: {lst}",
}
_KIND_W = {"sleeve": {"de": "Tülle", "en": "sleeve", "fr": "douille", "it": "boccola"},
           "stress plate": {"de": "Teller", "en": "stress plate", "fr": "plaquette", "it": "piastra"}}


def _no_kind(a: Any, va: list[str], want: str, lang: Lang) -> Draft | None:
    """The sheet lists partners, but none of the asked kind ("Welche Tülle für TPR-6,3?" asked for substrate and
    build-up, loop round 112: the rivet's sheet lists stress plates only)."""
    rows = [dict(r) for r in facts._q(f"SELECT * FROM combine_with WHERE family_key IN ({','.join('?' * len(va))})",
                                      tuple(va))]
    parts = [r for r in rows if (r["partner_type"] or "") in ("sleeve", "stress plate")]
    if not parts or any((r["partner_type"] or "") == want for r in rows):
        return None
    ev = _row_evidence("E1", rows[0], "combine_with", f"{rows[0]['family_code']} products to combine with: "
                       + "; ".join(f"{r['partner_code']} ({r['partner_type']})" for r in rows))
    lst = ", ".join(dict.fromkeys(r["partner_code"] for r in parts))
    txt = NO_KIND[lang].format(p=rows[0]["family_code"], k=_KIND_W[want][lang], lst=lst)
    d = Draft(route="template", confidence="Mittel")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} {_cite(ev)}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    d.refusal_category = "not_documented"
    return d


def partners_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    if sl.build_up_mm is not None or pr.issues or _NOT_PAIR.search(question) or not _WHICH_GOES.search(question):
        return None
    want = "stress plate" if _PLATE_W.search(question) else "sleeve" if _SLEEVE_W.search(question) else None
    res = [r for r in pr.resolved if r.family_known]
    if want is None or len(res) != 1:
        return None
    a = res[0]
    va = _variants(a)
    rows = [dict(r) for r in facts._q(f"SELECT * FROM combine_with WHERE family_key IN ({','.join('?' * len(va))})",
                                      tuple(va)) if (r["partner_type"] or "") == want]
    if rows:
        lst = list(dict.fromkeys(r["partner_code"] for r in rows))
        ev = _row_evidence("E1", rows[0], "combine_with", f"{rows[0]['family_code']} products to combine with: "
                           + "; ".join(f"{r['partner_code']} ({r['partner_type']})" for r in rows))
        label = _cite(ev)
    else:
        sv = {codes.strip_n(v) for v in va}
        kind = "Stress plate" if want == "stress plate" else "/ Sleeve"
        mx = [dict(r) for r in facts._q("SELECT * FROM system_matrix WHERE recommended")
              if codes.strip_n(r["fastener_key"] or "") in sv and (r["kind"] or "").endswith(kind)]
        if sl.substrate in _SUB_MX:
            mx = [r for r in mx if _SUB_MX[sl.substrate] in (r["substrate"] or "").lower()]
        if not mx:
            return _no_kind(a, va, want, lang)
        lst = list(dict.fromkeys(r["component_code"] for r in mx))
        src = facts.source_for(mx[0]["doc_id"], mx[0]["page"], mx[0]["page_pdf"])
        from ..core.types import EvidenceItem

        ev = EvidenceItem(id="E1", kind="row", source=src, table="system_matrix", score=1.0, row=mx[0],
                          text=f"{a.surface} marked: " + " | ".join(f"{r['substrate']}: {r['component_code']}" for r in mx))
        label = f"({src.label})"
    # the sheet's partners hold for the family: "BS-4,8 …", not "BS-4,8x140 …" (loop round 89)
    fam_code = (rows[0]["family_code"] if rows else None) or a.surface
    txt = PARTNERS[lang].format(p=fam_code, lst=", ".join(lst[:8]) + (", …" if len(lst) > 8 else ""))
    d = Draft(route="template", confidence="Hoch")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} {label}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
