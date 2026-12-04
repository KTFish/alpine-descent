"""Tools path: "welche Bits für TIA?" -> the tools on the product's own sheet ("products to combine with", SQL only).

Loop round 10: refused although the product sheet lists its drive bits, drill bits and drive bars. German site usage: "Bits" are drive bits, "Bohrer" drill bits, "Werkzeug" anything.
Not for speed / rpm questions (those are in the installation text, see paths/applicability.py _NOT_APPLIC).
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.types import Claim, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .guards import foreign
from .template import _cite, _row_evidence

_DRIVE = re.compile(r"(?<!drill )\bbits?\b|antrieb|drive bit|embout|inserto|\btorx\b", re.I)
_DRILL = re.compile(r"bohrer|drill bit|forets?\b|mèche|punt[ae] (?:da|per) (?:trapano|forare)|punta\b|sds|zvk", re.I)
_TOOL = re.compile(r"werkzeug|\btools?\b|outil|attrezz|zubehör|accessor|setzwerkzeug|verlänger|extension|rallong|prolung",
                   re.I)
_SPEED = re.compile(r"drehzahl|rpm|u/min|tr/min|giri", re.I)

KIND = {
    "drive": {"de": "Antriebs-Bits", "en": "drive bits", "fr": "embouts", "it": "inserti"},
    "drill": {"de": "Bohrer", "en": "drill bits", "fr": "forets", "it": "punte"},
    "bar": {"de": "Antriebsstangen / Verlängerungen / Adapter", "en": "drive bars / extensions / adapters",
            "fr": "barres d'entraînement / rallonges / adaptateurs", "it": "aste / prolunghe / adattatori"},
}
T = {
    "de": "Laut Produktdatenblatt {p} passende {k}: {lst}",
    "en": "Per the {p} product sheet, matching {k}: {lst}",
    "fr": "Selon la fiche produit {p}, {k} adaptés : {lst}",
    "it": "Secondo la scheda prodotto {p}, {k} adatti: {lst}",
}


_PURPOSE = (
    (re.compile(r"höhe|hauteur|altezza|height|adjust|einstell|justier|régl|regol", re.I), "adjustment"),
    (re.compile(r"\bhalten\b|\bhält\b|\bhold|\btenir\b|\btenere\b|\bring\b", re.I), "to hold"),
)
# product codes inside a tool description ("To be used with drive bar <code> or <code>")
_CODE_IN_DESC = re.compile(r"\b[A-Z]{1,4}[¼½\"0-9]*-[A-Z0-9][\w,.\"¼½-]*\d[\w\"¼½-]*")
PURPOSE_T = {
    "de": "Laut Produktdatenblatt {p}: {t} (zu verwenden mit {w})",
    "en": "Per the {p} product sheet: {t} (to be used with {w})",
    "fr": "Selon la fiche produit {p} : {t} (à utiliser avec {w})",
    "it": "Secondo la scheda prodotto {p}: {t} (da usare con {w})",
}


def _kind(r: dict[str, Any]) -> str:
    # the description's first sentence names the item ("<size> drive bit with …", "Drill bit with …", "Drive bar …",
    # "Adapter …")
    head = (r.get("description") or "").lower().split(".")[0]
    if "drill bit" in head:
        return "drill"
    if "drive bit" in head and "drive bar" not in head.split("drive bit")[0]:
        return "drive"
    return "bar"


def tools_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    if _SPEED.search(question) or foreign(question):
        return None
    if re.search("durchmesser|diameter|diamètre|diametro", question, re.I):
        return None  # a value of the Application table, not a tool list ("drill bit diameter for <product>?", round 17)
    want = [k for k, rx in (("drive", _DRIVE), ("drill", _DRILL)) if rx.search(question)]
    if not want and not _TOOL.search(question):
        return None
    want = want or ["drive", "drill", "bar"]
    fams = {r.family for r in pr.resolved if r.family}
    if len(fams) != 1:
        return None
    fam = next(iter(fams))
    keys = {fam, codes.strip_n(fam)}
    rows = [dict(r) for r in facts._q(
        f"SELECT * FROM combine_with WHERE partner_type='tool' AND family_key IN ({','.join('?' * len(keys))})", tuple(keys))]
    if not rows:
        return None
    d = Draft(route="template", confidence="Hoch")
    p = rows[0]["family_code"]
    # a purpose in the question ("régler la hauteur", "Tülle halten"): only the tool made for it, with what it is used
    # with (C15 SY-069: all drive bits were listed for the height-adjustment question)
    for rx, kw in _PURPOSE:
        if rx.search(question):
            sel = [r for r in rows if kw in (r.get("description") or "").lower()]
            if sel:
                ev = _row_evidence("E1", sel[0], "combine_with", f"{p} products to combine with (tools): "
                                   + " | ".join(f"{r['partner_code']}: {r['description']}" for r in sel))
                d.evidence.append(ev)
                for r in sel:
                    partners = [c for c in _CODE_IN_DESC.findall(r.get("description") or "") if c not in (r["partner_code"], p)]
                    txt = PURPOSE_T[lang].format(p=p, t=r["partner_code"], w=", ".join(dict.fromkeys(partners)))
                    if not partners:
                        txt = txt.split(" (")[0]
                    d.sentences.append(f"{txt} {_cite(ev)}.")
                    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
                return d
    for k in want:
        sel = [r for r in rows if _kind(r) == k]
        if not sel:
            continue
        ev = _row_evidence(f"E{len(d.evidence) + 1}", sel[0], "combine_with",
                           f"{p} products to combine with (tools): " + " | ".join(f"{r['partner_code']}: {r['description']}" for r in sel))
        d.evidence.append(ev)
        lst = ", ".join(r["partner_code"] for r in sel)
        txt = T[lang].format(p=p, k=KIND[k][lang], lst=lst)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d if d.claims else None
