"""DoP path: "DoP of <product>?" answered from the parsed Declaration of Performance row (SQL only).

The writer missed these (loop round 7: "DoP number of BS-4,8?" -> "not documented"; retrieval returned the DoPs
of other products). Every value comes from the product's own DoP row; nothing is generated.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..core import codes
from ..core.types import Claim, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .guards import foreign
from .template import _cite, _row_evidence

DOP_Q = re.compile(r"\bdop\b|leistungserkl|declaration of performance|déclaration de(?:s)? performance|"
                   r"dichiarazione di prestazion", re.I)
_FIRE = re.compile(r"fire|brand|feu|fuoco|incendi", re.I)
# a fire-behaviour question about one product is answered by its DoP even when the DoP is not named
# ("Ist DT-4,8 brandschutztechnisch geprüft?", loop round 15)
_FIRE_Q = re.compile(r"brandschutz|brandverhalten|brandklasse|baustoffklasse|feuerwiderstand|fire (?:class|rating|safety|"
                     r"resistance|behaviou?r|protection|performance)|réaction au feu|résistance au feu|"
                     r"reazione al fuoco|resistenza al fuoco|antincendio", re.I)
_LANGS = re.compile(r"sprach|language|langue|lingu", re.I)
_CERT = re.compile(r"\beta\b|zertifikat|certific|notified|benannte|organisme|organismo|avcp|ead\b", re.I)

HEAD = {
    "de": "Leistungserklärung (DoP) {p}: Nr. {ref}, ausgestellt {date}, Grundlage {eta}, AVCP-System {avcp}",
    "en": "Declaration of Performance (DoP) {p}: no. {ref}, issued {date}, based on {eta}, AVCP system {avcp}",
    "fr": "Déclaration des performances (DoP) {p} : n° {ref}, émise le {date}, base {eta}, système AVCP {avcp}",
    "it": "Dichiarazione di prestazione (DoP) {p}: n. {ref}, emessa il {date}, base {eta}, sistema AVCP {avcp}",
}
ASSESS = {"de": "Bewertung / Zertifikat: {v}", "en": "Assessment / certificate: {v}",
          "fr": "Évaluation / certificat : {v}", "it": "Valutazione / certificato: {v}"}
FIRE = {"de": "Brandverhalten laut DoP: {v}", "en": "Fire safety performance according to the DoP: {v}",
        "fr": "Comportement au feu selon la DoP : {v}", "it": "Comportamento al fuoco secondo la DoP: {v}"}
LANGS = {"de": "Sprachfassungen: {v}", "en": "Language versions: {v}", "fr": "Versions linguistiques : {v}",
         "it": "Versioni linguistiche: {v}"}
CHARS = {"de": "Erklärte Leistungen: {v}", "en": "Declared performance: {v}", "fr": "Performances déclarées : {v}",
         "it": "Prestazioni dichiarate: {v}"}
# validity / acceptance questions are not answered by the DoP's content ("Is the DoP of BS-4,8 valid in the USA?")
_VALIDITY = re.compile(r"gültig|\bgilt\b|valid|accept|anerkannt|recogn|reconn|riconosc|\busa\b|\bus\b|america|canada|"
                       r"\buk\b|outside|außerhalb|ausserhalb|hors d|fuori|country|\bland\b|\bpays\b|paese", re.I)
_SKIP = {"intended_use", "avcp", "assessment", "dop_ref"}
_ETA_Q = re.compile(r"\beta\b|europäische technische bewertung|european technical assessment|"
                    r"évaluation technique européenne|valutazione tecnica europea", re.I)
_WHICH_ETA = re.compile(r"welche|which|what|quelle|quel\b|quale|gibt es|is there|y a-t-il|existe|c'è|esiste|"
                        r"nummer|number|numéro|numero|\bnr\b|\bno\b", re.I)
_IN_ETA = re.compile(r"\bdrin\b|enthalten|abgedeckt|aufgeführt|gelistet|included|covered|listed|part of|"
                     r"compris|inclus|couvert|incluso|compreso|coperto|\bin (?:der|the|l'|la) eta\b", re.I)


def dop_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    # "Welche ETA gilt für BS-4,8?": the product's DoP names its ETA (loop round 33 refused; the RAG answer to
    # "Is there an ETA for RP50n?" added a wrong standard). "gilt für" there asks which ETA, not where it is valid.
    # only "which ETA?" — "Ist ACS-N-6,1 in der ETA drin?" asks whether the ETA covers the product, which the DoP
    # head line does not answer (C26 SY-019 lost its RAG answer to a DoP dump)
    eta_q = bool(_ETA_Q.search(question) and _WHICH_ETA.search(question) and not _IN_ETA.search(question)) \
        and not DOP_Q.search(question)
    vq = re.sub(r"\b(?:gilt|gelten|applies|valid)\s+(?:für|for)\b", " ", question, flags=re.I) if eta_q else question
    if not (DOP_Q.search(question) or _FIRE_Q.search(question) or eta_q) or len(pr.resolved) != 1 \
            or _VALIDITY.search(vq) or foreign(question):
        return None
    r0 = pr.resolved[0]
    keys = {r0.key, r0.family or r0.key}
    keys |= {codes.strip_n(k) for k in keys}
    rows = [dict(r) for r in facts._q(
        f"SELECT * FROM dop WHERE code_key IN ({','.join('?' * len(keys))}) ORDER BY issue_date DESC", tuple(keys))]
    if not rows:
        return None
    r = rows[0]  # newest DoP wins
    try:
        f: dict[str, Any] = json.loads(r.get("fields") or "{}")
    except ValueError:
        f = {}
    p = r["product_code"]
    ev = _row_evidence("E1", r, "dop", f"DoP {p} {r.get('issue_date')} {r.get('eta_ref')} languages {r.get('languages')} "
                       + " | ".join(f"{k}: {v}" for k, v in f.items()))
    d = Draft(route="template", confidence="Hoch")
    d.evidence.append(ev)
    sents = [HEAD[lang].format(p=p, ref=f.get("dop_ref") or "–", date=r.get("issue_date") or "–",
                               eta=r.get("eta_ref") or "–", avcp=f.get("avcp") or "–")]
    specific = False
    if _CERT.search(question) and f.get("assessment"):
        sents.append(ASSESS[lang].format(v=f["assessment"]))
        specific = True
    if _FIRE.search(question) and f.get("Fire safety performance"):
        sents.append(FIRE[lang].format(v=f["Fire safety performance"]))
        specific = True
    if _LANGS.search(question) and r.get("languages"):
        sents.append(LANGS[lang].format(v=r["languages"].replace(",", ", ")))
        specific = True
    specific = specific or eta_q  # the head sentence names the ETA: no characteristics list
    if not specific:
        chars = "; ".join(f"{k}: {v}" for k, v in f.items() if k not in _SKIP)
        if chars:
            sents.append(CHARS[lang].format(v=chars))
    for s in sents:
        d.sentences.append(f"{s} {_cite(ev)}.")
        d.claims.append(Claim(text=s, evidence_ids=[ev.id], quote=ev.text))
    return d
