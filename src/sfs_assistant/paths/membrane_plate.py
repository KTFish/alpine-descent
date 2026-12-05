"""isoweld plate per membrane: "Which plate for an EPDM membrane with isoweld?" asked for substrate and CL (fresh
questions, 5 Dec), although the plate variant depends only on the membrane: every FI-P plate family has one variant
per membrane type (product sheets FI-P-6,8 / FI-P-16,0, Product Range). Lists the current variant rows of each FI-P
family for the membrane named; variants the supersession table replaces are left out. SQL only.
"""

from __future__ import annotations

import re

from ..core.types import Claim, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .template import _cite, _fmt_int, _membranes, _row_evidence, _row_membrane

_PLATE = re.compile(r"teller|plate|plaquette|rondelle|piastr|platte", re.I)
_ISOWELD = re.compile(r"isoweld|induktion|induction|induzione|FI-P", re.I)
_WHICH = re.compile(r"welche[rns]?|which|what|quel(?:le)?s?|qual[ei]?|wofür|for (?:a|an|the)|für (?:eine?n?|die|das)|"
                    r"pour (?:une?|la|le)|per (?:una?|la|il)", re.I)

T = {
    "de": "isoweld-Lastverteilteller für {m}-Bahnen laut Produktdatenblättern: {lst}",
    "en": "isoweld stress plates for {m} membranes per the product sheets: {lst}",
    "fr": "Plaquettes isoweld pour membranes {m} selon les fiches produit : {lst}",
    "it": "Piastre isoweld per membrane {m} secondo le schede prodotto: {lst}",
}
ROW = {
    "de": "{code} (Mat.-Nr. {no}, VPE {pu})",
    "en": "{code} (material no. {no}, PU {pu})",
    "fr": "{code} (n° matériel {no}, UE {pu})",
    "it": "{code} (n. materiale {no}, conf. {pu})",
}


def membrane_plate_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    memb = _membranes(question)
    fip = [r for r in pr.resolved if (r.family or "").startswith("FIP")]
    if not memb or "bit" in memb or not (_PLATE.search(question) or fip) or not _ISOWELD.search(question) \
            or not _WHICH.search(question):
        return None
    # a named product other than an FI-P plate family: not this question
    if len(fip) != len(pr.resolved):
        return None
    only = {r.family for r in fip}  # "FI-P-16,0 für EPDM schwarz": that family only
    replaced = {r["old_code"] for r in facts._q("SELECT old_code FROM supersession WHERE change_type='replace'")}
    rows = [dict(r) for r in facts._q(
        "SELECT * FROM product_range WHERE valid = 1 AND family_code LIKE 'FI-P-%' ORDER BY family_code, id")]
    for r in rows:
        try:
            import json

            r["description"] = json.loads(r.get("extra") or "{}").get("desc", "")
        except ValueError:
            r["description"] = ""
    hit = [r for r in rows if _row_membrane(r, memb) and r["product_code"] not in replaced
           and (not only or r["family_key"] in only)]
    if not hit:
        return None
    d = Draft(route="template", confidence="Hoch")
    d.notes.append("no_buildup_question")  # the plate variant does not depend on the build-up
    lst, cites = [], []
    for fam in dict.fromkeys(r["family_code"] for r in hit):
        fr = [r for r in hit if r["family_code"] == fam]
        ev = _row_evidence(f"E{len(d.evidence) + 1}", fr[0], "product_range", f"{fam} product range: " + " | ".join(
            f"{r['product_code']}: {r['description']}, material no. {r['material_no']}, PU {r['pu']}" for r in fr))
        d.evidence.append(ev)
        lst += [ROW[lang].format(code=r["product_code"], no=r["material_no"], pu=_fmt_int(r["pu"], lang)) for r in fr]
        cites.append(_cite(ev))
    m = "/".join(sorted(x.upper() for x in memb if x != "black")) or "EPDM"
    txt = T[lang].format(m=m, lst="; ".join(lst))
    d.sentences.append(f"{txt} {' '.join(cites)}.")
    d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
    return d
