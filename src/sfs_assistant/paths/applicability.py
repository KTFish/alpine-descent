"""Applicability path: one named fastener + one substrate -> the product sheet's Application table (SQL only).

"Kann man <fastener> in Holz verwenden?" -> the fastener's own sheet lists its substrates. Retrieval kept losing
this to other products' sheets that merely mention the fastener as a partner. The answer states what the sheet lists;
for an unlisted substrate it says "not listed" (a fact about the document), never "forbidden".
"""

from __future__ import annotations

import dataclasses
import json
import re
from typing import Any

from ..core.types import Claim, EvidenceItem, Lang, Slots
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .guards import foreign
from .selection import SUB_NAME
from .template import _cite, _row_evidence

# product-sheet substrate cell -> slot substrate
_MAP = (("aerated", "aerated"), ("structural concrete", "concrete"), ("concrete", "concrete"), ("steel", "steel"),
        ("timber", "timber"), ("wood", "timber"))

YES = {
    "de": "Laut Produktdatenblatt ist {p} für {sub} vorgesehen ({det})",
    "en": "According to the product sheet, {p} is intended for {sub} ({det})",
    "fr": "Selon la fiche produit, {p} est prévu pour {sub} ({det})",
    "it": "Secondo la scheda prodotto, {p} è previsto per {sub} ({det})",
}
# expert format for an unlisted substrate (gold SY-190): "Not documented. <product> is for <listed> only. For <asked>,
# use e.g. …" - the alternatives are the fasteners whose own sheets list the asked substrate
NO = {
    "de": "Nicht dokumentiert: Im Produktdatenblatt von {p} {verb} als Untergrund nur {lst} aufgeführt, {sub} nicht",
    "en": "Not documented: the {p} product sheet lists only {lst} as substrate, not {sub}",
    "fr": "Non documenté : la fiche produit {p} ne mentionne comme support que {lst}, pas {sub}",
    "it": "Non documentato: la scheda prodotto {p} indica come supporto solo {lst}, non {sub}",
}
ALT = {
    "de": "Für {sub} vorgesehen sind laut ihren Produktdatenblättern u. a.: {lst}",
    "en": "Product sheets that list {sub} as substrate include: {lst}",
    "fr": "Prévus pour {sub} selon leurs fiches produit, entre autres : {lst}",
    "it": "Previsti per {sub} secondo le loro schede prodotto, tra gli altri: {lst}",
}
# tool / speed questions are not about the substrate ("Welche Drehzahl und welches Gerät … BS-6,1 in Holz?")
_NOT_APPLIC = re.compile(r"drehzahl|rpm|u/min|tours?[ /]*(?:par )?min|gerät|werkzeug|\btools?\b|setzger|outil|attrezz|avvitatore|\bbits?\b|embout|"
                         # edge distance, spacing, loads are not in the Application table: answering with its values
                         # replies to a different question at High confidence (loop round 42)
                         r"randabstand|achsabstand|\babstand|edge distance|spacing|distance (?:au|du) bord|entraxe|"
                         r"interasse|distanza dal bordo|auszug|ausreiß|pull[- ]?out|tragfähigkeit|load capacity|"
                         r"\bkn\b|charge admissible|carico",
                         re.I)
DET = {
    "quality": {"de": "Qualität", "en": "quality", "fr": "qualité", "it": "qualità"},
    "thickness": {"de": "Dicke", "en": "thickness", "fr": "épaisseur", "it": "spessore"},
    "setting_depth": {"de": "Setztiefe", "en": "setting depth", "fr": "profondeur d'ancrage", "it": "profondità di posa"},
}


# only suitability / application-attribute questions; "quante scatole … in magazzino" or "für dicke Schalung"
# (a length request) must not get an applicability answer
_INTENT = re.compile(
    r"verwend|einsetz|nehmen|benutz|geeignet|möglich|\bok\b|okay|\bgeht\b|hält|halten|setzen in|\bin (?:holz|beton|porenbeton|stahl-?beton\w*)|"
    r"\buse\b|usable|suitable|possible|\binto\b|\bwork|convient|utilis|possible|adatt|usare|utilizz|va bene|"
    # "Kann ich BSA-N-4,8 auf Beton setzen?" (loop round 38 went to RAG and refused)
    r"kann (?:ich|man)|darf (?:ich|man)|can (?:i|you|we|it)\b|puis-je|peut-on|on peut|posso|si può|"
    # "Le TIA-T25-6,3 est-il compatible avec le béton cellulaire ?" / "Faut-il pré-percer le béton pour la DT-4,8 ?"
    # went to RAG and were refused (fresh questions, 5 Dec)
    r"kompatib|compatib|percer|perçage|percage|vorbohr|pre-?drill|preforar|"
    r"marche|fonctionne|funziona|klappt|passt|taugt|\bfit|\bok\?|"
    r"auch (?:für|in|auf)|also (?:for|in|on)|aussi (?:pour|dans|sur)|anche (?:per|in|su)|"  # loop round 68
    r"\b(?:in|für|for|on|pour|dans|per|su)\s+c\d{1,2}/\d{1,3}\b|"  # "DT-4,8 in C8/10?"
    r"wie tief|how deep|setztiefe|setting depth|profond|qualität|quality|qualité|qualità|"
    r"dicke|thickness|épaisseur|spessore|mindest|minimum|\bmin\b|bohr|drill|perç|forat|forar|preforo|punta|"
    # "Quanto deve essere spesso il calcestruzzo minimo per DT-4,8?" went to RAG, which answered C12/15 (round 52)
    r"\bspess[oa]\b|\bminim[oa]\b|\bépais\b|"
    # "TPR-L-6,3 auf Holz zulässig?" (loop round 13); the answer only reports what is listed, never "forbidden"
    r"zulässig|zugelassen|erlaubt|\bdarf|allowed|permitted|approved|admissible|autoris|admis|ammess|consentit",
    re.I,
)
_EXTRA = {
    "Pre-drill diameter": {"de": "Bohrdurchmesser", "en": "pre-drill diameter", "fr": "diamètre de pré-perçage",
                           "it": "diametro di preforo"},
    "Depth of pilot hole": {"de": "Bohrlochtiefe", "en": "depth of pilot hole", "fr": "profondeur du trou",
                            "it": "profondità del foro"},
}


_ASKS_DRILL = re.compile(r"bohr|drill|perç|percer|for[oa]\b|forat|forar|preforo", re.I)
_DASH = {"de": "im Datenblatt kein Wert angegeben (–)", "en": "no value given in the sheet (–)",
         "fr": "aucune valeur indiquée dans la fiche (–)", "it": "nessun valore indicato nella scheda (–)"}
_NOT_LISTED = {"de": "für diesen Untergrund im Datenblatt nicht angegeben", "en": "not given in the sheet for this substrate",
               "fr": "non indiqué dans la fiche pour ce support", "it": "non indicato nella scheda per questo supporto"}
_HOLE_DEPTH = re.compile(r"bohrloch|lochtiefe|hole depth|depth of (?:the )?(?:pilot )?hole|profondeur du trou|"
                         r"profondità del foro|wie tief|profond\w* (?:il |le |du |del )?(?:foro|trou)|"
                         r"bohrtiefe|drill(?:ing)? depth|profondeur de perçage|profondità di foratura", re.I)  # r97
# a starred pre-drill diameter has a footnote on the sheet (local conditions may need another diameter): it is
# kept, so the value is not read as absolute (loop round 36)
_STAR = {"de": "örtliche Bedingungen können einen anderen Bohrdurchmesser erfordern",
         "en": "local conditions might require an alternative pre-drill diameter",
         "fr": "les conditions locales peuvent exiger un autre diamètre de pré-perçage",
         "it": "le condizioni locali possono richiedere un diametro di preforo diverso"}
_DEEPER = re.compile(r"deeper than (?:the )?(?:actual )?setting depth", re.I)
_DEEPER_T = {"de": "tiefer als die Setztiefe", "en": "deeper than the setting depth",
             "fr": "plus profond que la profondeur d'ancrage", "it": "più profondo della profondità di posa"}


def _slot(cell: str) -> str | None:
    low = (cell or "").lower()
    return next((s for k, s in _MAP if k in low), None)


def _det(r: dict[str, Any], lang: Lang, question: str = "") -> str:
    parts = []
    q, th = (r.get("quality") or "").strip(), (r.get("thickness") or "").strip()
    if q.endswith("mm") and th in ("", "–", "-"):
        # one sheet's table is shifted by a column (a thickness in the quality column): show it as the thickness
        r = {**r, "quality": "–", "thickness": q}
    for col in ("quality", "thickness", "setting_depth"):
        v = (r.get(col) or "").strip()
        if v and v not in ("–", "-"):
            parts.append(f"{DET[col][lang]} {v}")
    try:
        extra = json.loads(r.get("extra") or "{}")
    except ValueError:
        extra = {}
    for k, names in _EXTRA.items():
        if k == "Depth of pilot hole" and not _HOLE_DEPTH.search(question):
            continue  # only when asked (C9d SY-018: the unasked pilot-hole depth counted as an invented value)
        raw = (extra.get(k) or "").strip()
        v = raw.rstrip("*").strip()
        if k == "Pre-drill diameter" and not raw and _ASKS_DRILL.search(question):
            # "Is pre-drilling needed for BS-4,8 in timber?" listed thickness and depth only (loop round 55): the
            # sheet's row has no pre-drill column for this substrate, said as such (no yes/no claimed)
            parts.append(f"{names[lang]}: {_NOT_LISTED[lang]}")
            continue
        if k == "Pre-drill diameter" and v in ("–", "-") and _ASKS_DRILL.search(question):
            # "TS-6,0 Bohrdurchmesser in Porenbeton?": the sheet's dash, said as such (loop round 25 left it out)
            parts.append(f"{names[lang]}: {_DASH[lang]}")
            continue
        if v and v not in ("–", "-"):
            star = k == "Pre-drill diameter" and raw.endswith("*")
            parts.append(f"{names[lang]} {_DEEPER.sub(_DEEPER_T[lang], v)}{'*' if star else ''}")
            if star:
                parts.append(f"*{_STAR[lang]}")
    out = "; ".join(parts)
    return out if lang == "en" else re.sub(r"(\d)\.(\d)", r"\1,\2", out)


BELOW = {
    "de": "Nicht dokumentiert: Laut Produktdatenblatt gilt für {p} in {sub}: {det} – {t} mm liegt unter der "
          "Mindestdicke von {m} mm",
    "en": "Not documented: the {p} product sheet requires for {sub}: {det} – {t} mm is below the minimum thickness of "
          "{m} mm",
    "fr": "Non documenté : la fiche produit {p} exige pour {sub} : {det} – {t} mm est inférieur à l'épaisseur minimale "
          "de {m} mm",
    "it": "Non documentato: la scheda prodotto {p} richiede per {sub}: {det} – {t} mm è inferiore allo spessore minimo "
          "di {m} mm",
}
BELOW_CLASS = {
    "de": "Nicht dokumentiert: Laut Produktdatenblatt gilt für {p} in {sub}: {det} – {c} liegt unter der "
          "Mindestfestigkeitsklasse {m}",
    "en": "Not documented: the {p} product sheet requires for {sub}: {det} – {c} is below the minimum strength class {m}",
    "fr": "Non documenté : la fiche produit {p} exige pour {sub} : {det} – {c} est inférieur à la classe de résistance "
          "minimale {m}",
    "it": "Non documentato: la scheda prodotto {p} richiede per {sub}: {det} – {c} è inferiore alla classe di "
          "resistenza minima {m}",
}
_CLASS = re.compile(r"\bC\s?(\d{1,2})\s?/\s?(\d{1,2})\b")


def _below_class(question: str, r: dict[str, Any]) -> tuple[str, str] | None:
    """(asked class, documented minimum class) when the question names a concrete class under the row's minimum."""
    m_min = re.search(r"min\.\s*" + _CLASS.pattern, r.get("quality") or "")
    m_q = _CLASS.search(question)
    if not m_min or not m_q:
        return None
    if int(m_q.group(1)) < int(m_min.group(1)):
        return f"C{m_q.group(1)}/{m_q.group(2)}", f"C{m_min.group(1)}/{m_min.group(2)}"
    return None


_MIN_MM = re.compile(r"min\.\s*(\d+(?:[.,]\d+)?)\s*mm")
_ASKED_MM = re.compile(r"(?<![\d,.×xX-])(\d{1,3}(?:[.,]\d{1,2})?)\s*mm", re.I)


def _num(x: float, lang: Lang) -> str:
    s = f"{x:g}"
    return s if lang == "en" else s.replace(".", ",")


def _below_min(question: str, sl: Slots, r: dict[str, Any]) -> tuple[float, float] | None:
    """(asked, documented minimum) when the question names a substrate thickness under the row's minimum."""
    cell = (r.get("thickness") or "").strip()
    if cell in ("", "–", "-"):
        cell = (r.get("quality") or "").strip()  # the shifted-column sheet (see _det)
    m = _MIN_MM.search(cell)
    if not m:
        return None
    t_min = float(m.group(1).replace(",", "."))
    asked: list[float] = []
    if sl.substrate == "steel":
        from .selection import _SHEET

        ms = _SHEET.search(question)
        if ms:
            asked.append(float(next(g for g in ms.groups() if g).replace(",", ".")))
    else:
        for x in _ASKED_MM.findall(question):
            v = float(x.replace(",", "."))
            if v != sl.build_up_mm:
                asked.append(v)
    small = [v for v in asked if v < t_min]
    return (small[0], t_min) if small else None


# substrates no SFS flat-roof sheet lists ("Kann ich TIA auch in Ziegel verwenden?" got the substrate clarify, loop
# round 15): the answer is the sheet's own substrate list, said as "not documented", never "forbidden"
_OTHER_SUB = re.compile(r"\b(?:ziegel\w*|mauerwerk|backstein|klinker|kalksandstein|brick\w*|masonry|brique\w*|"
                        r"maçonnerie|mattone|mattoni|muratura|laterizio|gips\w*|plaster\w*|plâtre|gesso|"
                        r"naturstein|natural stone|pierre naturelle|pietra naturale|glas|glass|verre|vetro|"
                        # metals other than steel ("BS-4,8 auch für Aluminium-Trapezblech?", loop round 40)
                        r"alu\w*|kupfer\w*|copper|cuivre|rame|zink\w*|zinc|"
                        # wood-fibre insulation boards are not a timber deck ("isotak auf Holzweichfaserplatten?" got
                        # "auf Holz einsetzbar" at High, loop round 56)
                        r"holz(?:weich)?faser\w*|weichfaser\w*|wood ?fib(?:re|er)\w*|fibre de bois|fibra di legno|"
                        # special concretes the sheets do not name ("DT-4,8 für Spannbeton?" got the normal-concrete
                        # values at High, loop round 60)
                        r"spannbeton\w*|vorgespannt\w*|prestressed|précontraint\w*|precompress\w*|hohldiel\w*|"
                        r"hohlkammer\w*|hollow[- ]core|leichtbeton\w*|lightweight concrete|béton léger|"
                        r"calcestruzzo leggero|"
                        # "Ist BS-4,8 für Sandwichpaneele geeignet?" got the description at High (loop round 61)
                        r"sandwich\w*|panneaux? sandwich|pannell\w* sandwich)\b", re.I)
# "DT-4,8 in Ziegel?": a preposition right before the substrate is intent enough (loop round 40 refused)
_PREP_SUB = re.compile(r"\b(?:in|auf|für|on|into|for|dans|sur|pour|en|su|nel|nella|per)\s+(?:\w+\s+)?$", re.I)


_VALUE = re.compile(r"durchmesser|diameter|diamètre|diametro|setztiefe|setting depth|wie tief|how deep|profond|"
                    r"bohrloch|pilot hole|bohrlochtiefe|einschraubtiefe|embedment|"
                    r"bohrtiefe|drill(?:ing)? depth|hole depth|profondeur de perçage|profondità di foratura", re.I)  # r97


CL_MEANS = {
    "de": "Die Klemmlänge (CL) ist die Gesamtdicke des zu befestigenden Dachaufbaus: von der Oberkante der "
          "Unterkonstruktion bis zur Oberkante der Abdichtung",
    "en": "The clamping length (CL) is the thickness of the whole roof build-up to be fastened, from the top of the "
          "substructure to the top of the waterproofing",
    "fr": "La longueur de serrage (CL) est l'épaisseur de tout le complexe de toiture à fixer, du dessus du support "
          "jusqu'au dessus de l'étanchéité",
    "it": "La lunghezza di serraggio (CL) è lo spessore dell'intero pacchetto di copertura da fissare, dal bordo "
          "superiore della struttura portante fino al bordo superiore dell'impermeabilizzazione",
}
_CL_MEANS_PAGE = re.compile(r"Klemml.nge[^.]{0,60}entspricht[^.]{0,20}Dicke[^.]{0,200}", re.S)
CL_DEF = {
    "de": "Laut Produktdatenblatt gilt: Befestigerlänge (L) = Klemmlänge (CL) + Setztiefe (SD)",
    "en": "Per the product sheet: fastener length (L) = clamping length (CL) + setting depth (SD)",
    "fr": "Selon la fiche produit : longueur de la fixation (L) = longueur de serrage (CL) + profondeur d'ancrage (SD)",
    "it": "Secondo la scheda prodotto: lunghezza del fissaggio (L) = lunghezza di serraggio (CL) + profondità di posa (SD)",
}
_CL_WORD = re.compile(r"klemmlänge|clamping length|longueur de serrage|lunghezza di serraggio|\bcl\b", re.I)


def cl_definition(question: str, lang: Lang) -> Draft | None:
    """"Was ist eine Klemmlänge?": the sheet's own formula. The writer inverted it ("CL = L + SD", loop round 24)."""
    from ..core.slots import _DEFINE

    if not (_DEFINE.search(question) and _CL_WORD.search(question)):
        return None
    rows = [dict(r) for r in facts._q("SELECT * FROM product_application WHERE extra LIKE ? ORDER BY id LIMIT 1",
                                      ("%Fastener length (L)%Clamping length (CL) + Setting depth (SD)%",))]
    if not rows:
        return None
    r = rows[0]
    d = Draft(route="template", confidence="Hoch")
    # the definition itself (C21 SY-064: the formula alone was judged a wrong definition); found by pattern, not by id
    for pg in facts._q("SELECT * FROM pages WHERE text LIKE ? AND text LIKE ? ORDER BY page_pdf LIMIT 5",
                       ("%Klemml%nge%entspricht%", "%Oberkante%")):
        m = _CL_MEANS_PAGE.search(pg["text"] or "")
        if m:
            src = facts.source_for(pg["doc_id"], pg["page_printed"], pg["page_pdf"])
            pev = EvidenceItem(id="E2", kind="page", source=src, text=pg["text"])
            d.evidence.append(pev)
            d.sentences.append(f"{CL_MEANS[lang]} ({src.label}).")
            d.claims.append(Claim(text=CL_MEANS[lang], evidence_ids=[pev.id], quote=m.group(0)))
            break
    ev = _row_evidence("E1", r, "product_application",
                       f"{r['family_code']}: Fastener length (L) = Clamping length (CL) + Setting depth (SD)")
    d.evidence.append(ev)
    d.sentences.append(f"{CL_DEF[lang]} {_cite(ev)}.")
    d.claims.append(Claim(text=CL_DEF[lang], evidence_ids=[ev.id], quote=ev.text))
    return d


_WHICH_SUB = re.compile(r"welche[rnms]? untergr\w*|auf welche[nm]? untergr\w*|für welche[nm]? untergr\w*|"
                        r"which substrates?|what substrates?|for which substrates?|quels? supports?|"
                        r"sur quels? supports?|quali supporti|quale supporto|su quali supporti", re.I)
SUBS = {
    "de": "Laut Produktdatenblatt ist {p} für folgende Untergründe vorgesehen: {lst}",
    "en": "Per the {p} product sheet, its substrates are: {lst}",
    "fr": "Selon la fiche produit {p}, les supports prévus sont : {lst}",
    "it": "Secondo la scheda prodotto {p}, i supporti previsti sono: {lst}",
}


def substrates_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    """"Welcher Untergrund für LBS-8,0?" -> the substrates of the product's Application table."""
    if not _WHICH_SUB.search(question) or pr.issues:
        return None
    fams = {r.family for r in pr.resolved if r.family}
    if len(fams) != 1:
        return None
    fam = next(iter(fams))
    rows = [dict(r) for r in facts._q("SELECT * FROM product_application WHERE family_key=?", (fam,))]
    rows = [r for r in rows if _slot(r["substrate"])]
    if not rows:
        return None
    names: list[str] = []
    for r in rows:
        n = SUB_NAME[_slot(r["substrate"]) or "concrete"][lang]
        if n not in names:
            names.append(n)
    p = rows[0]["family_code"]
    txt = SUBS[lang].format(p=p, lst=", ".join(names))
    d = Draft(route="template", confidence="Hoch")
    ev = _row_evidence("E1", rows[0], "product_application", _ev_text(p, rows))
    d.evidence.append(ev)
    d.sentences.append(f"{txt} {_cite(ev)}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    d.notes.append("no_buildup_question")
    return d


def only_substrate(pr: PremiseResult) -> str | None:
    """The one substrate slot that every named product with an Application table lists, if exactly one."""
    found: set[str] = set()
    for fam in {r.family for r in pr.resolved if r.family and r.family_known}:
        subs = {_slot(r["substrate"]) for r in facts._q("SELECT substrate FROM product_application WHERE family_key=?",
                                                         (fam,))} - {None}
        found |= subs  # type: ignore[arg-type]
    return next(iter(found)) if len(found) == 1 else None


def _other_substrate(word: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    fams = {r.family for r in pr.resolved if r.family}
    if len(fams) != 1:
        return None
    fam = next(iter(fams))
    rows = [dict(r) for r in facts._q("SELECT * FROM product_application WHERE family_key=?", (fam,))]
    rows = [r for r in rows if _slot(r["substrate"])]
    if not rows:
        return None
    names: list[str] = []
    for r in rows:
        n = SUB_NAME[_slot(r["substrate"]) or "concrete"][lang]
        if n not in names:
            names.append(n)
    p = rows[0]["family_code"]
    txt = NO[lang].format(p=p, lst=", ".join(names), sub=word, verb="ist" if len(names) == 1 else "sind")
    d = Draft(route="template", confidence="Hoch", refusal_category="not_documented")
    ev = _row_evidence("E1", rows[0], "product_application", _ev_text(p, rows))
    d.evidence.append(ev)
    d.sentences.append(f"{txt} {_cite(ev)}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d


def applicability_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang, force: bool = False) -> Draft | None:
    """force: skip the intent checks (a caller already knows the asked substrate is not on the sheet)."""
    if sl.substrate is None and not sl.board and _VALUE.search(question):
        # "What drill bit diameter for TI-T25-6,3?" (loop round 17): a value of a one-substrate product
        only = only_substrate(pr)
        if only:
            sl = dataclasses.replace(sl, substrate=only)
    m = _OTHER_SUB.search(question)
    # "Aluminium-Trapezblech" reads as steel deck to the slot rules; the metal word decides
    metal_deck = bool(m) and sl.substrate == "steel" and bool(re.match(r"alu|kupfer|copper|cuivre|rame|zink|zinc",
                                                                        m.group(0) if m else "", re.I))
    if (sl.substrate is None or metal_deck) and not sl.board and not pr.issues:
        if m and not foreign(question) and (_INTENT.search(question) or _PREP_SUB.search(question[:m.start()])
                                            or metal_deck):
            return _other_substrate(m.group(0), pr, lang)
    from .selection import _SHEET

    # a bare "SF-4,8 auf 0,6 mm Blech?" asks the same as "… ok?" (loop round 28 refused it)
    # a value of the sheet's Application table ("Which drill bit diameter for DT-4,8?" was refused, loop round 96)
    intent = (_INTENT.search(question) or (sl.substrate == "steel" and _SHEET.search(question))
              or _VALUE.search(question))
    na = _NOT_APPLIC.search(question)
    if na and na.group(0).lower().startswith("bit") and _VALUE.search(question):
        na = None  # "drill bit diameter" is the pre-drill diameter of the Application table (loop round 96)
    if sl.substrate not in SUB_NAME or pr.issues or (not force and (not intent or na)):
        return None
    if foreign(question):
        return None
    fams = {r.family for r in pr.resolved if r.family}
    if len(fams) != 1:
        return None
    fam = next(iter(fams))
    rows = facts.application_rows(fam) if hasattr(facts, "application_rows") else []
    rows = rows or [dict(r) for r in facts._q("SELECT * FROM product_application WHERE family_key=?", (fam,))]
    raw = [r for r in rows if (r["substrate"] or "").strip()]
    rows = [r for r in rows if _slot(r["substrate"])]
    if not rows and raw and not _VALUE.search(question):
        # the sheet names only a non-standard application ("Critical substrate"): say so instead of an RAG product
        # description ("Is TPR-6,3 suitable for aerated concrete?", loop round 79)
        p = raw[0]["family_code"]
        names = list(dict.fromkeys((r["substrate"] or "").strip() for r in raw))
        txt = RAW_NO[lang].format(p=p, lst=", ".join(names), sub=SUB_NAME[sl.substrate][lang])
        d = Draft(route="template", confidence="Mittel")
        d.refusal_category = "not_documented"
        ev = _row_evidence("E1", raw[0], "product_application", f"{p} application: " + "; ".join(names))
        d.evidence.append(ev)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
        return d
    if not rows:
        # no Application table (no product sheet of its own): the catalogue product index marks (ingest/visual.py)
        return _index_answer(question, sl, fam, lang)
    sub = SUB_NAME[sl.substrate][lang]
    p = rows[0]["family_code"]
    d = Draft(route="template")
    hit = [r for r in rows if _slot(r["substrate"]) == sl.substrate]
    below = _below_min(question, sl, hit[0]) if hit else None
    if below:
        # "BS-6,1 in Holz mit 15 mm Schalung ok?": the substrate is listed, but the asked thickness is under the
        # documented minimum (loop round 11: the bare "intended for timber (min. 18 mm)" read like a yes)
        r = hit[0]
        t_asked, t_min = below
        txt = BELOW[lang].format(p=p, sub=sub, det=_det(r, lang, question), t=_num(t_asked, lang), m=_num(t_min, lang))
        d.confidence = "Hoch"
        d.refusal_category = "not_documented"
        used = [r]
    elif hit and _below_class(question, hit[0]):
        # "TI-T25-6,3 dans du béton C8/10 ?" (loop round 19): concrete class under the sheet's minimum class
        r = hit[0]
        c_asked, c_min = _below_class(question, r)  # type: ignore[misc]
        txt = BELOW_CLASS[lang].format(p=p, sub=sub, det=_det(r, lang, question), c=c_asked, m=c_min)
        d.confidence = "Hoch"
        d.refusal_category = "not_documented"
        used = [r]
    elif hit:
        r = hit[0]
        txt = YES[lang].format(p=p, sub=sub, det=_det(r, lang, question)).replace(" ()", "")
        d.confidence = "Hoch"
        used = [r]
    else:
        names = []
        for r in rows:
            n = SUB_NAME[_slot(r["substrate"]) or "concrete"][lang]
            if n not in names:
                names.append(n)
        txt = NO[lang].format(p=p, lst=", ".join(names), sub=sub, verb="ist" if len(names) == 1 else "sind")
        d.confidence = "Hoch"
        d.refusal_category = "not_documented"
        used = rows
    ev = _row_evidence("E1", used[0], "product_application", _ev_text(p, used))
    d.evidence.append(ev)
    d.sentences.append(f"{txt} {_cite(ev)}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    if not hit:
        _alternatives(d, fam, sl.substrate, sub, lang)
    return d


RAW_NO = {
    "de": "Nicht eindeutig dokumentiert: Das Produktdatenblatt nennt für {p} als Anwendung nur „{lst}“; {sub} wird nicht ausdrücklich genannt",
    "en": "Not explicitly documented: the {p} product sheet names only \u201c{lst}\u201d as application; {sub} is not named explicitly",
    "fr": "Pas explicitement documenté : la fiche produit {p} indique seulement « {lst} » comme application ; {sub} n'est pas mentionné explicitement",
    "it": "Non documentato esplicitamente: la scheda prodotto {p} indica come applicazione solo «{lst}»; {sub} non è menzionato esplicitamente",
}
IDX_SUB = {**SUB_NAME,
           "pumice": {"de": "Bimsbeton", "en": "pumice concrete", "fr": "béton de ponce", "it": "calcestruzzo di pomice"},
           "critical": {"de": "kritische Untergründe", "en": "critical substrates", "fr": "supports critiques",
                        "it": "supporti critici"}}
IDX_YES = {
    "de": "Laut Produktindex des Flachdach-Katalogs ist {p} für {sub} markiert",
    "en": "The catalogue product index marks {p} for {sub}",
    "fr": "L'index produits du catalogue marque {p} pour {sub}",
    "it": "L'indice prodotti del catalogo indica {p} per {sub}",
}
IDX_NO = {
    "de": "Nicht dokumentiert: Der Produktindex des Flachdach-Katalogs markiert {p} nur für {lst}, nicht für {sub}",
    "en": "Not documented: the catalogue product index marks {p} only for {lst}, not for {sub}",
    "fr": "Non documenté : l'index produits du catalogue marque {p} uniquement pour {lst}, pas pour {sub}",
    "it": "Non documentato: l'indice prodotti del catalogo indica {p} solo per {lst}, non per {sub}",
}
# "Bimsbeton" contains "beton": the slot says concrete, the index has its own pumice column
_PUMICE = re.compile(r"bims|pumice|ponce|pomice", re.I)


def _index_answer(question: str, sl: Slots, fam: str, lang: Lang) -> Draft | None:
    if _VALUE.search(question):
        return None  # the index has marks, no depths or diameters ("LBS-S Setztiefe in Porenbeton?", loop round 17)
    rows = [dict(r) for r in facts._q("SELECT * FROM cat_product_index WHERE family_key=?", (fam,))]
    if not rows:
        return None
    want = "pumice" if _PUMICE.search(question) else sl.substrate
    if want not in IDX_SUB:
        return None
    p = rows[0]["code"]
    marked = [r["substrate"] for r in rows]
    src = facts.source_for(rows[0]["doc_id"], rows[0]["page_pdf"], rows[0]["page_pdf"])
    from ..core.types import EvidenceItem

    ev = EvidenceItem(id="E1", kind="row", source=src, table="cat_product_index", score=1.0,
                      text=f"Produktindex {p}: " + ", ".join(marked), row=rows[0])
    d = Draft(route="template", confidence="Hoch")
    sub = IDX_SUB[want][lang]
    if want in marked:
        txt = IDX_YES[lang].format(p=p, sub=sub)
    else:
        txt = IDX_NO[lang].format(p=p, sub=sub, lst=", ".join(IDX_SUB[m][lang] for m in marked))
        d.refusal_category = "not_documented"
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d


def _ev_text(p: str, rows: list[dict[str, Any]]) -> str:
    return f"{p} Application: " + "; ".join(
        f"{r['substrate']} {r.get('quality') or ''} {r.get('thickness') or ''} SD {r.get('setting_depth') or ''} "
        f"{r.get('extra') or ''}" for r in rows
    )


def _alternatives(d: Draft, fam: str, substrate: str, sub: str, lang: Lang, k: int = 4) -> None:
    """Fasteners whose own product sheet lists the asked substrate, each cited to its sheet."""
    seen: dict[str, dict[str, Any]] = {}
    for r in facts._q("SELECT * FROM product_application ORDER BY family_code"):
        r = dict(r)
        if r["family_key"] != fam and _slot(r["substrate"]) == substrate and r["family_code"] not in seen:
            seen[r["family_code"]] = r
    if not seen:
        return
    parts, names = [], []
    for n, (code, r) in enumerate(list(seen.items())[:k], 2):
        ev = _row_evidence(f"E{n}", r, "product_application", _ev_text(code, [r]))
        d.evidence.append(ev)
        parts.append(f"{code} {_cite(ev)}")
        names.append(code)
    d.sentences.append(ALT[lang].format(sub=sub, lst="; ".join(parts)) + ".")
    d.claims.append(Claim(text=ALT[lang].format(sub=sub, lst=", ".join(names)),
                          evidence_ids=[e.id for e in d.evidence[-len(names):]],
                          quote=" | ".join(e.text for e in d.evidence[-len(names):])))


# substrate overview without a named product: "Holzschalung 22mm, welche Schraube, min Einschraubtiefe?" (loop round 10)
_ATTR = re.compile(
    r"einschraubtiefe|setztiefe|verankerungstiefe|setting depth|embedment|profondeur d'ancrage|profondità di posa|"
    r"mindestdicke|mindeststärke|min(?:imum|dest|\.)?\s*(?:\w+\s+)?(?:dicke|stärke|thickness)|"
    r"épaisseur min|spessore min",
    re.I,
)
OVER = {
    "de": "Laut Produktdatenblättern für {sub}: {lst}",
    "en": "According to the product sheets for {sub}: {lst}",
    "fr": "Selon les fiches produit pour {sub} : {lst}",
    "it": "Secondo le schede prodotto per {sub}: {lst}",
}


_DECK_T = re.compile(r"(?:holz\w*|osb|sperrholz|schalung|brett\w*|plywood|timber|wood|planch\w*|bois|legno|"
                     r"beton\w*|concrete|béton|calcestruzzo)\s*(?:thickness|dicke|stärke|épaisseur|spessore)?\s*(?:von|of|de|di|mit|with)?\s*"
                     r"(\d{1,3}(?:[,.]\d)?)\s*mm|"
                     r"(\d{1,3}(?:[,.]\d)?)\s*mm\s*(?:dicke[rsn]?\s+|starke[rsn]?\s+|thick\s+)?(?:holz\w*|osb|sperrholz|"
                     r"schalung|plywood|timber|bois|legno|beton\w*|concrete|béton|calcestruzzo)", re.I)
# the tool, not the hole: "Bohrschrauber Drehzahl für Beton?" is not asking for pre-drill diameters
_DRILL_TOOL = re.compile(r"schrauber|drehzahl|\brpm\b|tours|giri|akku|cordless|visseuse|avvitatore|drehmoment|torque|"
                         r"couple|coppia|setzger|bohrmaschine|drilling machine|perceuse|trapano", re.I)
# drilling THROUGH a sleeve / plate / membrane is a procedure question, not the substrate's pre-drill diameters
# (C36 SY-045 "Posso forare attraverso la tulle nel calcestruzzo?" got the per-fastener diameter list: FP)
_DRILL_THROUGH = re.compile(r"\b(?:durch|through|attraverso|à travers|a travers|tra(?:mite)?)\b|"
                            r"tülle|sleeve|douille|boccol|tulle|teller|plate|plaquette|piastr|membran|bahn", re.I)
DRILL_LEAD = {
    "all": {
        "de": "Für {sub} nennen alle hier dokumentierten Produktdatenblätter einen Bohrdurchmesser (vorbohren)",
        "en": "For {sub}, every product sheet documented here gives a pre-drill diameter (pre-drilling)",
        "fr": "Pour {sub}, toutes les fiches produit documentées ici indiquent un diamètre de pré-perçage",
        "it": "Per {sub}, tutte le schede prodotto qui documentate indicano un diametro di preforo",
    },
    "none": {
        "de": "Für {sub} nennen die hier dokumentierten Produktdatenblätter keinen Bohrdurchmesser",
        "en": "For {sub}, the product sheets documented here give no pre-drill diameter",
        "fr": "Pour {sub}, les fiches produit documentées ici n'indiquent aucun diamètre de pré-perçage",
        "it": "Per {sub}, le schede prodotto qui documentate non indicano alcun diametro di preforo",
    },
}
T_CMP = {
    "some": {
        "de": "Mit {t} mm Dicke erfüllen laut Produktdatenblatt nur diese Befestiger für {sub} die Mindestdicke: {lst}",
        "en": "With {t} mm, only these fasteners meet the minimum thickness for {sub} per their product sheets: {lst}",
        "fr": "Avec {t} mm, seules ces fixations respectent l'épaisseur minimale pour {sub} selon leur fiche produit : {lst}",
        "it": "Con {t} mm, solo questi fissaggi rispettano lo spessore minimo per {sub} secondo la scheda prodotto: {lst}",
    },
    "below": {
        "de": "Nicht dokumentiert: {t} mm liegt unter der Mindestdicke aller hier dokumentierten Befestiger für {sub}",
        "en": "Not documented: {t} mm is below the minimum thickness of every fastener documented here for {sub}",
        "fr": "Non documenté : {t} mm est inférieur à l'épaisseur minimale de toutes les fixations documentées ici pour {sub}",
        "it": "Non documentato: {t} mm è inferiore allo spessore minimo di tutti i fissaggi qui documentati per {sub}",
    },
    "ok": {
        "de": "{t} mm erfüllt die Mindestdicke der hier dokumentierten Befestiger für {sub}",
        "en": "{t} mm meets the minimum thickness of the fasteners documented here for {sub}",
        "fr": "{t} mm respecte l'épaisseur minimale des fixations documentées ici pour {sub}",
        "it": "{t} mm rispetta lo spessore minimo dei fissaggi qui documentati per {sub}",
    },
}


def overview_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    # "Brauche ich bei OSB 15 mm eine andere Schraube?" / "Kann ich in Sperrholz 12 mm befestigen?" name a deck
    # thickness and no product (loop round 104 asked back / refused): the minimum thicknesses answer it
    from .deck_thickness import _INSUL

    # "Rockwool insulation with isotak on concrete 160 mm" is a build-up, not a slab (probe, 5 Dec)
    dt = _DECK_T.search(question) if sl.substrate in ("timber", "concrete") and sl.build_up_mm is None         and not _INSUL.search(question) else None
    # "Muss ich bei Porenbeton vorbohren?" got an RAG "must pre-drill" from the concrete row of TS-6,0 (loop round
    # 116, the sheet's aerated row has "–"): the substrate's pre-drill values per fastener, as the sheets give them
    drill = bool(_ASKS_DRILL.search(question)) and not dt and not _DRILL_TOOL.search(question) \
        and not _DRILL_THROUGH.search(question)
    if pr.resolved or sl.substrate not in SUB_NAME or not (_ATTR.search(question) or dt or drill) or foreign(question):
        return None
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in facts._q("SELECT * FROM product_application ORDER BY family_code"):
        r = dict(r)
        if _slot(r["substrate"]) != sl.substrate:
            continue
        det = _det(r, lang, question) if drill else _det({**r, "extra": "{}"}, lang)
        if det:
            groups.setdefault(det, []).append(r)
    if not groups:
        return None
    d = Draft(route="template", confidence="Hoch")
    sub = SUB_NAME[sl.substrate][lang]
    parts, plain = [], []
    for det, rows in groups.items():
        cites = []
        for r in rows:
            ev = _row_evidence(f"E{len(d.evidence) + 1}", r, "product_application", _ev_text(r["family_code"], [r]))
            d.evidence.append(ev)
            cites.append(f"{r['family_code']} {_cite(ev)}")
        parts.append(f"{det}: " + ", ".join(cites))
        plain.append(f"{det}: " + ", ".join(r["family_code"] for r in rows))
    if drill:
        vals = [(json.loads(r.get("extra") or "{}") or {}).get("Pre-drill diameter", "") for rows in groups.values()
                for r in rows]
        num = [v for v in vals if re.search(r"\d", v or "")]
        lead = DRILL_LEAD["all" if num and len(num) == len(vals) else "none" if not num else None] \
            if (not num or len(num) == len(vals)) else None
        if lead:
            txt = lead[lang].format(sub=sub)
            d.sentences.insert(0, txt + ".")
            d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence],
                                  quote=" | ".join(e.text for e in d.evidence)))
            if not num:
                d.confidence = "Mittel"
    if dt:
        t = float((dt.group(1) or dt.group(2)).replace(",", "."))
        mins = [float(m.group(1).replace(",", ".")) for rows in groups.values() for r in rows
                for m in [re.search(r"min\.\s*(\d+(?:[,.]\d+)?)\s*mm", r.get("thickness") or "")] if m]
        kind = "below" if mins and all(t < x for x in mins) else "ok" if mins and all(t >= x for x in mins) else None
        tt = (dt.group(1) or dt.group(2))
        if mins and kind is None:
            # some meet the minimum, some do not ("Kann ich in 40 mm Beton befestigen?", round 105): name the ones
            def tmin(r: dict[str, Any]) -> float | None:
                m = re.search(r"min\.\s*(\d+(?:[,.]\d+)?)\s*mm", r.get("thickness") or "")
                return float(m.group(1).replace(",", ".")) if m else None
            fam_ok = [r["family_code"] for rows in groups.values() for r in rows if (tmin(r) or 1e9) <= t]
            txt = T_CMP["some"][lang].format(t=tt, sub=sub, lst=", ".join(dict.fromkeys(fam_ok)))
            d.sentences.insert(0, txt + ".")
            d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence],
                                  quote=" | ".join(e.text for e in d.evidence)))
        if kind:
            txt = T_CMP[kind][lang].format(t=tt, sub=sub)
            d.sentences.insert(0, txt + ".")
            d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence],
                                  quote=" | ".join(e.text for e in d.evidence)))
            if kind == "below":
                d.refusal_category = "not_documented"
    d.sentences.append(OVER[lang].format(sub=sub, lst="; ".join(parts)) + ".")
    d.claims.append(Claim(text=OVER[lang].format(sub=sub, lst="; ".join(plain)),
                          evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
    d.notes.append("no_buildup_question")
    return d


# --- products without a product sheet: the catalogue product page's "Label:" / value lines (loop round 124) ---
# "FB-S-T25-7,5 Bohrdurchmesser?" was refused: no sheet, no product_application row, but the catalogue's own
# product page lists "Vorbohrdurchmesser:" / "4,8 mm (…)". Quoted verbatim (German labels as printed).
_CAT_LABELS = {
    "drill": re.compile(r"^(?:vorbohrdurchmesser|tiefe der vorbohrung)$", re.I),
    "depth": re.compile(r"^(?:setztiefe|tiefe der vorbohrung)$", re.I),
    "quality": re.compile(r"^(?:qualität de[rs] \w+|dicke des befestigungsuntergrunds)$", re.I),
}
_CAT_Q = {
    "drill": re.compile(r"bohr|drill|perç|percer|forat|preforo", re.I),
    "depth": re.compile(r"setztiefe|setting depth|einschraubtiefe|embedment|profondeur d'ancrage|profondità di posa|"
                        r"wie tief|how deep", re.I),
    "quality": re.compile(r"qualität|quality|qualité|qualità|festigkeit|güte|dicke des untergrund", re.I),
}
CAT_SPEC = {
    "de": "Laut Flachdach-Katalog für {p}: {lst}",
    "en": "Per the flat-roof catalogue for {p}: {lst}",
    "fr": "Selon le catalogue toiture plate pour {p} : {lst}",
    "it": "Secondo il catalogo tetti piani per {p}: {lst}",
}


def _cat_pairs(text: str) -> list[tuple[str, str]]:
    lines = [x.strip() for x in (text or "").split("\n")]
    out = []
    for i, x in enumerate(lines[:-1]):
        if x.endswith(":") and 3 < len(x) < 40 and lines[i + 1] and not lines[i + 1].endswith(":"):
            out.append((x[:-1].strip(), lines[i + 1]))
    return out


def catalogue_spec_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    res = [r for r in pr.resolved if r.family_known]
    if len(res) != 1 or pr.issues:
        return None
    kinds = [k for k, rx in _CAT_Q.items() if rx.search(question)]
    if not kinds:
        return None
    fam = re.sub(r"\s*[x×X]\s?\d+.*$", "", res[0].surface)  # the printed code, without a length
    if facts._q("SELECT 1 FROM product_application WHERE family_code=? LIMIT 1", (fam,)):
        return None  # a product sheet exists: applicability_answer owns it
    best = None
    for pg in facts._q("SELECT p.doc_id, p.page_printed AS page, p.page_pdf, p.text FROM pages p JOIN docs d "
                       "ON d.doc_id=p.doc_id WHERE d.role='core' AND d.title LIKE '%Flachdach-Katalog%' "
                       "AND p.text LIKE ? AND p.text LIKE '%Anwendung%'", (f"%{fam}%",)):
        pairs = [(lab, v) for lab, v in _cat_pairs(pg["text"]) if any(_CAT_LABELS[k].match(lab) for k in kinds)]
        if pairs and (best is None or len(pg["text"]) < len(best[0]["text"])):
            best = (pg, pairs)
    if best is None:
        return None
    pg, pairs = best
    src = facts.source_for(pg["doc_id"], pg["page"], pg["page_pdf"])
    from ..core.types import EvidenceItem

    quote = "; ".join(f"{lab}: {v}" for lab, v in pairs)
    ev = EvidenceItem(id="E1", kind="page", source=src, table=None, score=1.0, row=None, text=f"{fam}: {quote}")
    txt = CAT_SPEC[lang].format(p=fam, lst=quote)
    d = Draft(route="template", confidence="Hoch")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d


# ---- drilling through a sleeve (C36/C37 SY-045 refused): FR Info 2019/008 releases it officially. The memo is the
# newest document on the subject (only 2016/021 on SDS bits is older). Answer only when "through" + a sleeve word +
# a drill word are all in the question; a plate or membrane is not covered by the memo.
_THROUGH = re.compile(r"\b(?:durch|through|attraverso|à travers|a travers)\b", re.I)
_SLEEVE_ONLY = re.compile(r"tülle|tuelle|hülse|sleeve|douille|boccol|\btull[ei]\b", re.I)
DRILL_THROUGH = {
    "de": "Ja: Laut FR Info 2019/008 ist das Durchbohren der Tüllen mit SDS-Bohrern bis max. 5,2 mm Durchmesser "
          "offiziell freigegeben; in Tests (PA- und PP-Tüllen) wurde kein negativer Einfluss auf die Leistung festgestellt",
    "en": "Yes: per FR Info 2019/008, drilling through the sleeves with SDS drill bits of max. 5.2 mm diameter is "
          "officially released; tests (PA and PP sleeves) showed no negative influence on performance",
    "fr": "Oui : selon la FR Info 2019/008, le perçage à travers les douilles avec des forets SDS de 5,2 mm de diamètre "
          "max. est officiellement autorisé ; les essais (douilles PA et PP) n'ont montré aucune influence négative",
    "it": "Sì: secondo la FR Info 2019/008 è ufficialmente consentito forare attraverso le tulle con punte SDS di "
          "diametro max. 5,2 mm; nelle prove (tulle in PA e PP) non è stata riscontrata alcuna influenza negativa",
}


def drill_through_answer(question: str, lang: Lang) -> Draft | None:
    if not (_THROUGH.search(question) and _SLEEVE_ONLY.search(question) and _ASKS_DRILL.search(question)):
        return None
    rows = facts._q("SELECT p.doc_id, p.page_printed AS page, p.page_pdf, p.text FROM pages p JOIN docs d "
                    "ON d.doc_id=p.doc_id WHERE d.family='fr_info' AND p.text LIKE '%drill through sleeves%' "
                    "AND p.text LIKE '%5,2mm%' ORDER BY d.doc_date DESC LIMIT 1")
    if not rows:
        return None
    r = rows[0]
    src = facts.source_for(r["doc_id"], r["page"] or 1, r["page_pdf"])
    quote = ("No. 2019/008. Tests with PA and PP sleeves. Therefore please see this FR Info as official release to drill through sleeves with SDS drill bits with max. "
             "diameter of 5,2mm. In summary we could not find any negative influence to the overall performance")
    ev = EvidenceItem(id="E1", kind="page", source=src, table=None, score=1.0, text=quote, row=None)
    txt = DRILL_THROUGH[lang]
    d = Draft(route="template", confidence="Hoch")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=quote))
    return d


# ---- corrosion protection / painted fasteners (FS-X08 "lackierte Befestiger?", SY-055 "corrosion protection per ETA?"
# were refused): the current ETA (23/0859 v2) states the coating per material; a painted version is in no document
_CORR = re.compile(r"korrosion|corros|beschicht|coating|revêtement|rivestiment|durocoat|rost|rust|ruggine|rouille", re.I)
_PAINT = re.compile(r"lackiert|farbig|farblack|eingefärbt|painted|colou?red|peint|(?<!p)laqu|vernicia|colorat", re.I)
_ENV = re.compile(r"meer|sea|marin|küste|coast|côte|costa|aggressiv|aggressive|chlor|schwimmbad|pool|piscin|salz|salt", re.I)
CORR = {
    "de": "Laut ETA haben Befestiger aus Kohlenstoffstahl den Chrom-VI-freien Korrosionsschutz Durocoat®; Edelstahl-"
          "Befestiger sind aus SS304/A2 oder SS316/A4",
    "en": "Per the ETA, carbon steel fasteners have the chrome-6-free corrosion protection Durocoat®; stainless steel "
          "fasteners are made in grade SS304/A2 or SS316/A4",
    "fr": "Selon l'ETA, les fixations en acier au carbone ont la protection anticorrosion Durocoat® sans chrome VI ; les "
          "fixations inox sont en SS304/A2 ou SS316/A4",
    "it": "Secondo l'ETA, i fissaggi in acciaio al carbonio hanno la protezione anticorrosione Durocoat® senza cromo VI; "
          "i fissaggi inox sono in SS304/A2 o SS316/A4",
}
NO_PAINT = {
    "de": "Eine farblackierte Ausführung ist in den geprüften Unterlagen nicht dokumentiert.",
    "en": "A painted (coloured) version is not documented in the documents checked.",
    "fr": "Une version laquée (colorée) n'est pas documentée dans les documents consultés.",
    "it": "Una versione verniciata (colorata) non è documentata nei documenti consultati.",
}


def corrosion_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    paint = bool(_PAINT.search(question))
    if pr.resolved or _ENV.search(question) or not (paint or _CORR.search(question)):
        return None
    rows = facts._q("SELECT p.doc_id, p.page_printed AS page, p.page_pdf, p.text FROM pages p JOIN docs d "
                    "ON d.doc_id=p.doc_id WHERE d.family='eta' AND d.superseded_by IS NULL "
                    "AND p.text LIKE '%Durocoat%' ORDER BY d.doc_date DESC LIMIT 1")
    if not rows:
        return None
    r = rows[0]
    m = re.search(r"Carbon steel\s+fasteners have a corrosion protection of.*?SS316/A4\.", r["text"], re.S)
    if not m:
        return None
    quote = " ".join(m.group(0).split())
    src = facts.source_for(r["doc_id"], r["page"] or r["page_pdf"], r["page_pdf"])
    ev = EvidenceItem(id="E1", kind="page", source=src, table=None, score=1.0, text=quote, row=None)
    d = Draft(route="template", confidence="Niedrig" if paint else "Hoch")
    if paint:
        # FS-X08 gold: "not documented" first, then what is documented, at Niedrig
        d.sentences.append(NO_PAINT[lang])
        d.notes.append("not_documented")
    txt = CORR[lang]
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=quote))
    return d
