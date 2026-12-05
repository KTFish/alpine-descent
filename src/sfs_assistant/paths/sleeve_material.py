"""Sleeve material: "Gibt es Edelstahl-Tüllen für Holz?" was answered by the RAG writer with "stainless sleeves are
documented (e.g. BS-S-4,8, BS-S-6,1, IW-S-5,0)": those are fasteners, and every SFS sleeve sheet gives a plastic
material (polypropylene PP or polyamide PA6). Quotes the material line of each sleeve sheet; a metal sleeve is
not documented. SQL over the sheets' page 1; Sika private-label sheets excluded.
"""

from __future__ import annotations

import re

from ..core.types import Claim, EvidenceItem, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft

_SLEEVE = re.compile(r"tülle|sleeve|douille|boccol|hülse", re.I)
# the material of the sleeve itself, next to the sleeve word ("Edelstahl-Tüllen", "douilles en inox", "metal sleeves");
# not the deck ("Tülle für Stahltrapezblech" is a selection question)
_M = (r"(?:edelstahl|stainless(?: steel)?|inox|metall?(?:ique)?|métal|metallo|alumin\w*)"
      r"(?![\w-]*(?:schraub|befestig|anker|dübel|blech|deck|trapez|profil|screw|fastener|anchor|\s+(?:screws?|fasteners?|vis|vite|viti|fixations?|deck|sheet)))")
_S = r"(?:tülle|sleeve|douille|boccol|hülse)\w*"
_W = r"(?:(?!vis(?![a-z])|vite|viti|screw|schraub|befestig|fixation|fastener|anker|anchor)\w+\W+)"  # no fastener between
_METAL = re.compile(rf"{_M}[\w-]*\W+{_W}{{0,2}}?{_S}|{_M}-?{_S}|{_S}\W+{_W}{{0,2}}?{_M}",
                    re.I)
_MAT = re.compile(r"Material:\n([^\n]+)")
_DESC = re.compile(r"Description\n([^\n]+)")

T = {
    "de": "Laut Produktdatenblättern sind die SFS-Tüllen aus Kunststoff: {lst}. Eine Tülle aus Metall oder Edelstahl ist "
    "in den Unterlagen nicht dokumentiert",
    "en": "Per the product sheets, SFS sleeves are made of plastic: {lst}. A metal or stainless steel sleeve is not "
    "documented",
    "fr": "Selon les fiches produit, les douilles SFS sont en plastique : {lst}. Une douille en métal ou en inox n'est "
    "pas documentée",
    "it": "Secondo le schede prodotto, le boccole SFS sono in plastica: {lst}. Una boccola in metallo o in acciaio inox "
    "non è documentata",
}


def sleeve_material_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    if not _METAL.search(question):
        return None
    if pr.resolved:  # a named product: its own sheet answers (applicability / describe paths)
        return None
    rows = facts._q(
        "SELECT d.doc_id, d.title, p.page_pdf, p.text FROM pages p JOIN docs d ON d.doc_id = p.doc_id "
        "WHERE d.role = 'core' AND d.title LIKE 'Product Sheet%' AND d.title NOT LIKE '%Sarnafast%' "
        "AND d.title NOT LIKE '%Sarnabar%' AND p.page_pdf = 1 ORDER BY d.title")
    found = []
    for r in rows:
        m, desc = _MAT.search(r["text"] or ""), _DESC.search(r["text"] or "")
        if not (m and desc and re.match(r"\S+ \(\w+\) sleeve", desc.group(1))):
            continue
        found.append((r, m.group(1).strip()))
    if not found or any(not re.search(r"poly", mat, re.I) for _, mat in found):
        return None  # a sleeve sheet without a plastic material: do not claim "all plastic"
    d = Draft(route="template", confidence="Hoch", refusal_category="not_documented")
    d.notes.append("no_buildup_question")
    for r, mat in found:
        src = facts.source_for(r["doc_id"], r["page_pdf"], r["page_pdf"])
        code = r["title"].replace("Product Sheet", "").strip()
        d.evidence.append(EvidenceItem(id=f"E{len(d.evidence) + 1}", kind="row", source=src, table="pages", score=1.0,
                                       text=f"{code} Material: {mat}"))
    lst = "; ".join(f"{e.text.split(' Material: ')[0]} ({e.text.split(' Material: ')[1]})" for e in d.evidence)
    txt = T[lang].format(lst=lst)
    cites = " ".join(f"({e.source.label})" for e in d.evidence)
    d.sentences.append(f"{txt} {cites}.")
    d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
    return d
