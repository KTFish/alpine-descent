"""Hardboard pre-drilling path: board + cover-board thickness + system (+ membrane) -> pre-drill yes/no, from the
curated hardboard_predrill table (SQL). The LLM never interprets this table: in eval, the 8B writer weakened
"Yes" (= required) to "recommended", which only "Yes*" means (footnote).
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from ..core.types import Claim, Lang, Slots
from ..retrieval import facts
from .base import Draft
from .template import _cite, _row_evidence

PREDRILL_WORDS = re.compile(r"vorbohr|pre-?drill|predrill|percer|pré-?perç|preforo|forare|prefor", re.I)
_MATERIAL = re.compile(r"carbon|carbone|carbonio|kohlenstoff|inox|stainless|edelstahl|rostfrei|verzinkt|galvani", re.I)
# table words in the answer language (loop round 22: "Carbon steel: kein Vorbohren erforderlich" in German answers)
MATERIAL = {
    "Carbon steel": {"de": "Kohlenstoffstahl", "en": "carbon steel", "fr": "acier au carbone", "it": "acciaio al carbonio"},
    "Stainless steel": {"de": "Edelstahl", "en": "stainless steel", "fr": "acier inoxydable", "it": "acciaio inossidabile"},
}
SYSTEM_KEY = {"isotak": "isotak", "isofast": "isofast", "isoweld": "isoweld"}

VALUE = {
    "Yes": {"de": "Vorbohren erforderlich", "en": "pre-drilling required", "fr": "pré-perçage nécessaire", "it": "preforatura necessaria"},
    "Yes*": {"de": "Vorbohren empfohlen", "en": "pre-drilling recommended", "fr": "pré-perçage recommandé", "it": "preforatura consigliata"},
    "No": {"de": "kein Vorbohren erforderlich", "en": "no pre-drilling required", "fr": "pas de pré-perçage nécessaire", "it": "preforatura non necessaria"},
    "No*": {"de": "kein Vorbohren erforderlich (siehe Fußnote)", "en": "no pre-drilling required (see footnote)", "fr": "pas de pré-perçage nécessaire (voir note)", "it": "preforatura non necessaria (vedi nota)"},
    "N/A": {"de": "nicht anwendbar", "en": "not applicable", "fr": "non applicable", "it": "non applicabile"},
}
MEMB = {
    "without": {"de": "ohne Abdichtungsbahn", "en": "without membrane", "fr": "sans membrane", "it": "senza membrana"},
    "with": {"de": "mit Abdichtungsbahn", "en": "with membrane", "fr": "avec membrane", "it": "con membrana"},
}
LINE = {
    "de": "{board}, Deckplatte {t} mm, {system}, {memb}: {val}",
    "en": "{board}, cover board {t} mm, {system}, {memb}: {val}",
    "fr": "{board}, panneau {t} mm, {system}, {memb} : {val}",
    "it": "{board}, pannello {t} mm, {system}, {memb}: {val}",
}
ASK_T = {
    "de": "Wie dick ist die Deckplatte (dokumentiert: {lst} mm)?",
    "en": "How thick is the cover board (documented: {lst} mm)?",
    "fr": "Quelle est l'épaisseur du panneau (documenté : {lst} mm) ?",
    "it": "Qual è lo spessore del pannello (documentato: {lst} mm)?",
}
ASK_S = {
    "de": "Welches System wird verwendet (isotak® Tülle, isofast® Teller oder isoweld®)?",
    "en": "Which system is used (isotak® sleeve, isofast® plate or isoweld®)?",
    "fr": "Quel système est utilisé (douille isotak®, plaquette isofast® ou isoweld®) ?",
    "it": "Quale sistema viene utilizzato (boccola isotak®, rondella isofast® o isoweld®)?",
}


NOT_DOC = {
    "de": "Nicht dokumentiert: Die Vorbohr-Empfehlung für {board} nennt Deckplatten von {lst} mm, aber keine von {t} mm",
    "en": "Not documented: the pre-drilling recommendation for {board} lists cover boards of {lst} mm, but none of {t} mm",
    "fr": "Non documenté : la recommandation de pré-perçage pour {board} indique des panneaux de {lst} mm, mais aucun de {t} mm",
    "it": "Non documentato: la raccomandazione di preforatura per {board} indica pannelli da {lst} mm, ma nessuno da {t} mm",
}


def is_predrill_question(text: str, sl: Slots) -> bool:
    # a board + system + screw material question reads the same table ("Fermacell ... isotak avec vis acier carbone,
    # ça va ?" went to the writer and got a confident generic answer, C19 SY-086)
    return bool(sl.board) and bool(PREDRILL_WORDS.search(text) or (sl.system and _MATERIAL.search(text)))


def _thickness(text: str) -> str | None:
    m = re.search(r"(\d{1,2}(?:[.,]\d)?)\s*mm", text)
    # "DensDeck 6,4 with isotak": a decimal without unit, not part of a product code (BS-4,8 / 4,8x60)
    m = m or re.search(r"(?<![-\w,.])(\d{1,2}[.,]\d)(?![\d×xX])", text)
    return m.group(1).replace(".", ",") if m else None


def _vals(cell: str) -> set[float]:
    """'12,5' -> {12.5}; '10.0 / 12.5' -> {10.0, 12.5}."""
    out = set()
    for x in re.findall(r"\d+(?:[.,]\d+)?", cell or ""):
        out.add(float(x.replace(",", ".")))
    return out


def _fmt(v: float, lang: Lang) -> str:
    s = f"{v:g}"
    return s.replace(".", ",") if lang in ("de", "fr", "it") else s


def hardboard_answer(question: str, sl: Slots, lang: Lang) -> Draft | None:
    rows = [r for r in facts.hardboard_rows(sl.board or "") if r["value"] != "note"]
    if not rows:
        return None
    if sl.system:
        rows = [r for r in rows if SYSTEM_KEY.get(sl.system, "") in (r["system"] or "").lower()]
        if not rows:
            return None
    # isoweld has two variants on these sheets: "full metal(lic)" vs "sleeve" named -> only that one (C37 SY-159: a
    # "full metal" question also got the sleeve row, which reads as a contradiction)
    variant = ("full metallic" if re.search(r"full\s*metal|vollmetall|tout\s*m[ée]tal|completamente\s*metall|"
                                            r"tutto\s*metallo", question, re.I)
               else "sleeve" if re.search(r"sleeve|tülle|hülse|douille|boccol|\btulle", question, re.I) else None)
    if variant:
        rows = [r for r in rows if variant in (r["system"] or "").lower()] or rows
    t = _thickness(question)
    tf = float(t.replace(",", ".")) if t else None
    covers = {r["cover_mm"] for r in rows if r["cover_mm"] not in (None, "-")}
    documented = sorted({v for c in covers for v in _vals(c)})
    d = Draft(route="template")
    if tf is None or tf not in documented:
        if tf is not None:
            # a thickness that is not documented: do not extrapolate, and say so from the table itself. Before, this
            # fell through to RAG, which read the board's sheet as a yes (the 108-case benchmark, D06: 8 mm Aquapanel)
            r0 = rows[0]
            ev = _row_evidence("E1", r0, "hardboard_predrill", " | ".join(dict.fromkeys(
                f"{r['board']} cover {r['cover_mm']} mm roof {r['roof_mm']} {r['system']}" for r in rows)))
            txt = NOT_DOC[lang].format(board=r0["board"], lst=", ".join(_fmt(v, lang) for v in documented),
                                       t=_fmt(tf, lang))
            d.evidence.append(ev)
            d.sentences.append(f"{txt} {_cite(ev)}.")
            d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
            d.refusal_category = "not_documented"
            return d
        d = Draft(route="clarify", confidence="Mittel")
        d.clarifying_question = ASK_T[lang].format(lst=", ".join(_fmt(v, lang) for v in documented))
        return d
    # cover board only (roof board '-') when present; the question gives a single board thickness
    hit = [r for r in rows if r["cover_mm"] not in (None, "-") and tf in _vals(r["cover_mm"])]
    sel = [r for r in hit if r["roof_mm"] in (None, "-")] or hit
    systems = {r["system"] for r in sel}
    if not sl.system and len({r["value"] for r in sel}) > 1 and len(systems) > 1:
        d = Draft(route="clarify", confidence="Mittel")
        d.clarifying_question = ASK_S[lang]
        return d
    membranes = ("with",) if sl.membrane else ("without", "with")
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in sel:
        if r["membrane"] in membranes:
            grouped[(r["system"], r["membrane"])].append(r)
    n = 0
    for (system, memb), rs in sorted(grouped.items()):
        vals = {r["value"] for r in rs}
        if len(vals) != 1:
            # value differs by material (carbon / stainless): state per material
            parts = []
            for r in rs:
                mat = MATERIAL.get(r["material"], {}).get(lang, r["material"])
                parts.append(f"{mat}: {VALUE.get(r['value'], {}).get(lang, r['value'])}")
            val = "; ".join(dict.fromkeys(parts))
        else:
            v = vals.pop()
            val = VALUE.get(v, {}).get(lang, v)
        n += 1
        r0 = rs[0]
        ev_text = " | ".join(
            f"{r['board']} cover {r['cover_mm']} mm roof {r['roof_mm']} {r['system']} {r['membrane']} membrane "
            f"{r['material']}: {r['value']}" + (f" ({r['footnote']})" if r.get("footnote") else "")
            for r in rs
        )
        ev = _row_evidence(f"E{n}", r0, "hardboard_predrill", ev_text)
        txt = LINE[lang].format(board=r0["board"], t=_fmt(tf, lang), system=system, memb=MEMB[memb][lang], val=val)
        d.evidence.append(ev)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    if not d.claims:
        return None
    return d
