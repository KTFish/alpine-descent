"""Product sheet page-1 description and material line, quoted.

"Was ist der Unterschied zwischen BS-4,8 und BS-S-4,8?" / "Is DT-4,8 stainless?" were refused (loop round 28): each
sheet's first page opens with a one-paragraph description ("Self-drilling <material> fastener with <drive> for
<substrates>.") and a "Material:" line. This path quotes those lines, read from the page text at runtime.
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.types import Claim, EvidenceItem, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft

_DIFF = re.compile(r"unterschied|unterscheid|difference|differ|différence|differenza|vs\.?\b|versus", re.I)
_MAT = re.compile(r"edelstahl|rostfrei|nichtrostend|stainless|inox|kohlenstoffstahl|carbon steel|acier carbone|"
                  r"aus welchem (?:material|werkstoff|stahl)|welches? material\b|werkstoff|what material|made of|"
                  r"quel matériau|en quoi est|di che materiale|quale materiale", re.I)
# a range / number lookup is never a description question ("welche Materialnummer hat die 300 mm?" matched
# "welche Material" and lost its range answer, C24 FS-003)
_LOOKUP = re.compile(r"materialnummer|material[- ]?(?:no|nr|number)|art\.?-?nr|artikelnummer|numéro|codice|länge|"
                     r"length|longueur|lunghezz|\bve\b|\bpu\b|verpackung|packag", re.I)
# "RP75n wofür nimmt man die?": what the product is for = its sheet's description (loop round 38 asked for a CL)
_PURPOSE = re.compile(r"wofür|wozu|what is (?:the |a |an )?\S+ (?:used )?for|what (?:is it|are they) (?:used )?for|"
                      r"used for\b|à quoi sert|sert à quoi|à quoi servent|a cosa serve|a che serve|per cosa si usa|"
                      r"^\W*(?:was ist|what is|qu'est-ce que|cos'è)\s+(?:die|der|das|eine?|the|an?|la|le|l'|il)?\s*"
                      r"[A-Z][\w,.-]*\d[\w,.-]*\s*\??\s*$", re.I)
_DESC = re.compile(r"\bDescription\s+(.+?)(?=\s+(?:Material\b|Available as|Approvals|Product range|"
                   r"Products to combine|Installation|For applications)|$)", re.S)
_MATLINE = re.compile(r"\bMaterial:\s*(.+?)(?=\s+(?:Corrosion|Head|Sleeve|Colour|Color|•)|\n|$)", re.S)

LEAD = {
    "de": "Laut Produktdatenblatt {p}: „{q}“",
    "en": "Per the {p} product sheet: \"{q}\"",
    "fr": "Selon la fiche produit {p} : « {q} »",
    "it": "Secondo la scheda prodotto {p}: «{q}»",
}
SIBLING = {
    "de": "Als Edelstahlvariante dokumentiert: {p} – „{q}“",
    "en": "Documented stainless variant: {p} – \"{q}\"",
    "fr": "Variante inox documentée : {p} – « {q} »",
    "it": "Variante inox documentata: {p} – «{q}»",
}
_STAINLESS_Q = re.compile(r"edelstahl|rostfrei|nichtrostend|stainless|inox|\bA[24]\b", re.I)
MAT = {"de": "Material", "en": "material", "fr": "matériau", "it": "materiale"}


def _sheet_page1(fam_key: str) -> dict[str, Any] | None:
    rows = facts.range_rows(fam_key) or [dict(r) for r in facts._q(
        "SELECT * FROM product_application WHERE family_key=? LIMIT 1", (fam_key,))]
    if not rows:
        return None
    pg = facts._q("SELECT * FROM pages WHERE doc_id=? AND page_pdf=1", (rows[0]["doc_id"],))
    return dict(pg[0]) if pg else None


def _sentences(txt: str, k: int = 2) -> str:
    parts = re.split(r"(?<=\.)\s+", " ".join(txt.split()))
    return " ".join(parts[:k]).strip()


def describe_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    res = list({r.family: r for r in pr.resolved if r.family_known and r.family and r.length is None}.values())
    if _LOOKUP.search(question):
        return None
    diff, mat = bool(_DIFF.search(question)), bool(_MAT.search(question))
    purpose = bool(_PURPOSE.search(question)) and len(res) == 1 and not diff
    if pr.issues or not ((diff and len(res) == 2) or (mat and len(res) == 1 and not diff) or purpose):
        return None
    d = Draft(route="template", confidence="Hoch")
    d.notes.append("describe")  # a description answers "what is it for": no build-up question appended
    for n, r in enumerate(res, 1):
        pg = _sheet_page1(codes.strip_n(r.family) if not facts.range_rows(r.family) else r.family)
        if not pg:
            return None
        text = pg["text"] or ""
        m = _DESC.search(text)
        if not m:
            return None
        q = _sentences(m.group(1))
        ml = _MATLINE.search(text)
        if mat and ml:
            line = " ".join(ml.group(1).split())
            # a material line wrapped after a comma: take the next line too
            nxt = text[ml.end():].lstrip("\n").split("\n", 1)[0].strip()
            if line.endswith(",") and nxt and ":" not in nxt:
                line = f"{line} {nxt}"
            q = f"{q} {MAT['en'].capitalize()}: {line.rstrip(',;')}"
        src = facts.source_for(pg["doc_id"], pg["page_printed"], pg["page_pdf"])
        ev = EvidenceItem(id=f"E{n}", kind="page", source=src, text=text)
        txt = LEAD[lang].format(p=r.surface, q=q)
        d.evidence.append(ev)
        d.sentences.append(f"{txt} ({src.label}).")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=q))
    if mat and len(res) == 1 and _STAINLESS_Q.search(question) and "-S-" not in res[0].surface:
        # "Gibt es die DT-4,8 in Edelstahl A4?" got only the carbon sheet (loop round 51): name the documented
        # stainless variant (<prefix>-S-<size>) with its own sheet line, if there is one
        sib = re.sub(r"^([A-Z]+\d*)-", r"\1-S-", res[0].surface)
        pg = _sheet_page1(codes.key(sib)) if sib != res[0].surface else None
        m = _DESC.search(pg["text"] or "") if pg else None
        ml = _MATLINE.search(pg["text"] or "") if pg else None
        if pg and m and ml:
            q = f"{_sentences(m.group(1), 1)} {MAT['en'].capitalize()}: {' '.join(ml.group(1).split()).rstrip(',;')}"
            src = facts.source_for(pg["doc_id"], pg["page_printed"], pg["page_pdf"])
            ev = EvidenceItem(id=f"E{len(d.evidence) + 1}", kind="page", source=src, text=pg["text"] or "")
            txt = SIBLING[lang].format(p=sib, q=q)
            d.evidence.append(ev)
            d.sentences.append(f"{txt} ({src.label}).")
            d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=q))
    return d
