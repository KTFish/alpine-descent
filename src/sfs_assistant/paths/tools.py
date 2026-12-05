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
from . import refusal
from .template import _cite, _row_evidence

_DRIVE = re.compile(r"(?<!drill )\bbits?\b|antrieb|drive bit|embout|inserto|\btorx\b", re.I)
_DRILL = re.compile(r"bohrer|drill bit|forets?\b|mèche|punt[ae] (?:da|per) (?:trapano|forare)|punta\b|sds|zvk", re.I)
_TOOL = re.compile(r"werkzeug|\btools?\b|outil|attrezz|zubehör|accessor|setzwerkzeug|verlänger|extension|rallong|prolung",
                   re.I)
# setting machines ("Welches Setzgerät für BS-4,8?" got the drill/rpm requirements, loop round 31)
MACHINE = re.compile(r"setzger|setzautomat|installation tool|setting tool|outil de pose|attrezz\w* di posa|"
                     # "Womit setze ich die TPR-6,3?" got an unrelated RAG answer in English at High (5 Dec night)
                     r"womit.{0,30}(?:setz|montier|install)|(?:setz|montier)\w*\s+womit|with what.{0,30}(?:set|install)|"
                     r"avec quoi.{0,30}(?:pos|install|mont)|con (?:cosa|che cosa).{0,30}(?:pos|install|mont)|"
                     r"automatic|automati[cq]|avvitatore automatico|"
                     # isoweld welding devices ("Brauche ich für isoweld eine Induktionsmaschine?", loop round 37)
                     r"schwei(?:ß|ss)ger|schwei(?:ß|ss)masch|indukt\w*(?:masch|ger)|weld\w* (?:machine|device|tool|unit)|"
                     r"induction (?:machine|device|tool|welder)|soudeuse|appareil (?:à|a) induction|saldatrice|"
                     r"macchina a induzione", re.I)
_WELD = re.compile(r"schwei(?:ß|ss)|weld|indukt|induct|induz|soud|sald", re.I)
_SPEED = re.compile(r"drehzahl|rpm|u/min|tr/min|tours?[ /]*(?:par )?min|vitesse de rotation|giri|velocità di rotazione", re.I)

KIND = {
    "machine": {"de": "Setzgeräte", "en": "installation tools", "fr": "outils de pose", "it": "attrezzi di posa"},
    "drive": {"de": "Antriebs-Bits", "en": "drive bits", "fr": "embouts", "it": "inserti"},
    "drill": {"de": "Bohrer", "en": "drill bits", "fr": "forets", "it": "punte"},
    "bar": {"de": "Antriebsstangen / Verlängerungen / Adapter", "en": "drive bars / extensions / adapters",
            "fr": "barres d'entraînement / rallonges / adaptateurs", "it": "aste / prolunghe / adattatori"},
}
WELDER = {"de": "Induktionsschweißgeräte", "en": "induction welding tools", "fr": "appareils de soudage par induction",
          "it": "saldatrici a induzione"}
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
    if re.match(r"(?:hex \d+ )?socket\b", head):
        return "drive"  # "HEX 8 socket with 3/8 square drive": the driving part for a hex-head fastener (loop round 28)
    if "installation tool" in head or "welding tool" in head:
        return "machine"  # IF240 / IT260 are setting tools, not bars or adapters
    return "bar"


def tools_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    if _SPEED.search(question) or foreign(question):
        return None
    if re.search(r"\b(?:ohne|without|sans|senza|manuell\w*|manual\w*|à la main|a mano|von hand)\b", question, re.I):
        return None  # "auch ohne Setzgerät?" asks whether manual installation works, not which tool (loop round 48)
    if re.search("durchmesser|diameter|diamètre|diametro", question, re.I):
        return None  # a value of the Application table, not a tool list ("drill bit diameter for <product>?", round 17)
    want = [k for k, rx in (("machine", MACHINE), ("drive", _DRIVE), ("drill", _DRILL)) if rx.search(question)]
    if not want and not _TOOL.search(question):
        return None
    want = want or ["machine", "drive", "drill", "bar"]
    fams = {r.family for r in pr.resolved if r.family}
    if not fams and "machine" in want and re.search(r"isoweld", question, re.I):
        if not _WELD.search(re.sub(r"isoweld", " ", question, flags=re.I)):  # the system name itself says "weld"
            # "Welches Setzgerät für isoweld?": welding device or fastener setting tool? Ask (C27 SY-002 guessed)
            return refusal.clarify(lang, "ask_isoweld_tool")
        # a system named, no product: the plates whose sheets list the system's own devices
        fams = {r["family_key"] for r in facts._q(
            "SELECT family_key FROM combine_with WHERE partner_type='tool' AND partner_code LIKE 'ISOWELD%' "
            "ORDER BY family_key LIMIT 1")}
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
        if k == "machine":
            # an installation tool's description names the fasteners it sets: not for the
            # loose variant that shares the sheet
            sel = [r for r in sel if p in (r.get("description") or "") or not _CODE_IN_DESC.search(r.get("description") or "")]
        if not sel:
            continue
        ev = _row_evidence(f"E{len(d.evidence) + 1}", sel[0], "combine_with",
                           f"{p} products to combine with (tools): " + " | ".join(f"{r['partner_code']}: {r['description']}" for r in sel))
        d.evidence.append(ev)
        lst = ", ".join(r["partner_code"] for r in sel)
        label = KIND[k][lang]
        if k == "machine" and all("welding tool" in (r.get("description") or "").lower() for r in sel):
            label = WELDER[lang]
        txt = T[lang].format(p=p, k=label, lst=lst)
        if k == "machine":
            # the machine's own scope (which fasteners / pre-assembled sleeves it sets): quoted, so nobody
            # buys it for the loose fastener
            def scope(desc: str) -> str:
                sents = [x.strip() for x in desc.split(". ") if x.strip()]
                out = sents[:1]
                if sents and not _CODE_IN_DESC.search(sents[0]) and len(sents) > 1:
                    out.append(sents[1])  # IF240: the fastener codes are in the second sentence
                return ". ".join(out).rstrip(".")

            txt += " — " + "; ".join(f"{r['partner_code']}: \"{scope(r.get('description') or '')}\"" for r in sel)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d if d.claims else None
