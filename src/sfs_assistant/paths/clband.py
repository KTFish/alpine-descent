"""CL -> length from a product sheet's own clamping-length band ("TPR-6,3 pour épaisseur à fixer 100 mm, quelle
longueur ?", C39 SY-156 went to RAG and was refused). Only TPR-6,3, BSA-N-4,8 and ASTL50/75 have a "CL min / CL max"
column in their product range table; every row whose band contains the user's CL is listed (bands overlap, so two
rows can fit). A merged cell (no CL min) takes the value of the row above, as printed. SQL only.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..core.types import Claim, Lang, Slots
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .template import _cite, _fmt_int, _fmt_mm, _row_evidence

_LEN_Q = re.compile(r"läng|lang|length|long|longueur|lunghezz|welche|which|what|quel|qual|größe|size|taille", re.I)

T = {
    "de": "Für CL {cl} mm laut Produktdatenblatt: {lst}",
    "en": "For CL {cl} mm per the product sheet: {lst}",
    "fr": "Pour CL {cl} mm selon la fiche produit : {lst}",
    "it": "Per CL {cl} mm secondo la scheda prodotto: {lst}",
}
ROW = {
    "de": "{code} (CL {lo}–{hi} mm, Mat.-Nr. {no}, VPE {pu})",
    "en": "{code} (CL {lo}–{hi} mm, material no. {no}, PU {pu})",
    "fr": "{code} (CL {lo}–{hi} mm, n° matériel {no}, UE {pu})",
    "it": "{code} (CL {lo}–{hi} mm, n. materiale {no}, conf. {pu})",
}
NONE = {
    "de": "Für CL {cl} mm ist im Produktdatenblatt {p} keine Länge aufgeführt (dokumentiert: CL {lo}–{hi} mm)",
    "en": "No length of {p} is listed in its product sheet for CL {cl} mm (documented: CL {lo}–{hi} mm)",
    "fr": "Aucune longueur de {p} n'est indiquée dans sa fiche produit pour CL {cl} mm (documenté : CL {lo}–{hi} mm)",
    "it": "Nessuna lunghezza di {p} è indicata nella scheda prodotto per CL {cl} mm (documentato: CL {lo}–{hi} mm)",
}


def _num(v: Any) -> float | None:
    m = re.match(r"\s*(\d+(?:[.,]\d+)?)", str(v or ""))
    return float(m.group(1).replace(",", ".")) if m else None


def _bands(family: str) -> list[dict[str, Any]]:
    rows = [dict(r) for r in facts._q(
        "SELECT * FROM product_range WHERE valid = 1 AND (family_key = ? OR family_key = ?) ORDER BY id",
        (family, family.rstrip("N")))]
    out, last_lo = [], None
    for r in rows:
        try:
            ex = json.loads(r.get("extra") or "{}")
        except ValueError:
            continue
        hi = _num(ex.get("cl_max"))
        lo = _num(ex.get("cl_min"))
        if hi is None:
            continue
        lo = lo if lo is not None else last_lo  # merged cell
        if lo is None:
            continue
        last_lo = lo
        out.append({**r, "_lo": lo, "_hi": hi})
    return out


def clband_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    cl = sl.build_up_mm
    if cl is None or len(pr.resolved) != 1 or pr.resolved[0].length or not _LEN_Q.search(question):
        return None
    fam = pr.resolved[0].family
    if not fam:
        return None
    rows = _bands(fam)
    if len(rows) < 3:
        return None
    p = rows[0]["family_code"]
    d = Draft(route="template", confidence="Hoch")
    hit = [r for r in rows if r["_lo"] <= cl <= r["_hi"]]
    ev = _row_evidence("E1", (hit or rows)[0], "product_range", f"{p} product range (CL min – CL max): " + " | ".join(
        f"{r['product_code']}: CL {_fmt_mm(r['_lo'])}–{_fmt_mm(r['_hi'])}, material no. {r['material_no']}, PU {r['pu']}"
        for r in rows))
    d.evidence.append(ev)
    if not hit:
        lo, hi = min(r["_lo"] for r in rows), max(r["_hi"] for r in rows)
        txt = NONE[lang].format(cl=cl, p=p, lo=_fmt_mm(lo), hi=_fmt_mm(hi))
        d.confidence = "Mittel"
        d.notes.append("not_documented")
    else:
        txt = T[lang].format(cl=cl, lst="; ".join(ROW[lang].format(
            code=r["product_code"], lo=_fmt_mm(r["_lo"]), hi=_fmt_mm(r["_hi"]), no=r["material_no"],
            pu=_fmt_int(r["pu"], lang)) for r in hit))
    d.sentences.append(f"{txt} {_cite(ev)}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
