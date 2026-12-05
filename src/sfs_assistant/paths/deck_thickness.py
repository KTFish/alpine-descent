"""Substrate limits from the product sheets: a "which fastener" question that carries a constraint on the substrate.

The system overview lists every fastener per substrate. Answering a constrained question with that list was the one
false positive the fresh questions found (5 Dec): "Welche Schraube nehm ich für Trapezblech 0,5 mm?" listed all 11
steel-deck fasteners, although only BS-S-6,1 allows 0.5 mm. Batch 3 showed the same for "Holz mit nur 15 mm Schalung"
(every timber sheet: min. 18 mm), "Beton C8/10" (min. C12/15), "40 mm Betonplatte" (min. 40-60 mm), stainless-only
questions and an aluminium deck (no sheet lists aluminium).

product_application (one row per sheet and substrate) is filtered by the stated value:
- steel deck thickness: min. <= t; the max. is quoted, not filtered ("max. 2×1.25 mm" is two overlapping sheets)
- timber board thickness, concrete slab thickness: min. <= t
- concrete grade C a/b: the sheet's min. grade <= a
- stainless (Edelstahl, inox, A2/A4): codes with "-S-" (BS-S-4,8, IR2-S-4,8, DT-S-4,8, IW-S-5,0, LBS-S-8,0)
Sheets without a readable value are listed apart ("no minimum given"), never counted as allowed. SQL only; Sika
private-label sheets excluded.
"""

from __future__ import annotations

import re

from ..core.types import Claim, Lang
from ..retrieval import facts
from .base import Draft
from .template import _cite, _row_evidence

_ALU = re.compile(r"alu(?:minium|minum|minio)?(?![a-z])|alluminio", re.I)
_STEEL = re.compile(r"trapez|(?<!edel)stahl(?!beton)|(?<!stainless )(?<!stainless-)steel|tôle|bac acier|lamiera|grecata|(?<![a-z])blech", re.I)
# OSB / plywood like core/slots.py (timber); CEN TS 17659 (FR Info 2022_004) also asks OSB t >= 18 mm
_TIMBER = re.compile(r"holz|timber|wood|bois|legno|schalung|(?<![a-z])osb(?![a-z])|sperrholz|plywood|brett", re.I)
_CONCRETE = re.compile(r"beton|concrete|béton|calcestruzzo", re.I)
_AERATED = re.compile(r"porenbeton|gasbeton|aerated|cellulaire|cellulare|ytong", re.I)
_STAINLESS = re.compile(r"edelstahl|stainless|inox|(?<![\w-])A[24](?![\w-])", re.I)
_INSUL = re.compile(r"dämm|insul|isol|aufbau|build|klemm|clamp|serrage|serraggio|(?<![a-z])cl(?![a-z])", re.I)
_SLAB = re.compile(r"platte|decke|slab|dalle|soletta|dick|thick|stark|stärke|épais|spess", re.I)
# a sleeve, plate, tool or bit question is not a "which fastener" question ("Gibt es Edelstahl-Tüllen für Holz?")
_NOT_FASTENER = re.compile(r"tülle|sleeve|douille|boccol|hülse|teller|plate|plaquette|rondelle|piastr|rondell|bit|"
                           r"bohrer|drill|foret|punta|werkzeug|tool|outil|utensil|setzger|gerät", re.I)
# one unnamed screw ("La vite va bene per lamiera da 1 mm?", C49 SY-165): ask which, do not list. Any other wording
# with a limit is a "which fastener" question ("Schraube für Trapezblech 0,5 mm?" was refused, advisor probe)
_ONE = re.compile(r"(?<![a-zäöü])(?:la|die|the|le|il|der|das|diese|this|cette|questa)\s+(?:vite|schraube|screw|vis|"
                  r"befestiger|fastener|fixation|fissaggio|dübel|anker)(?![a-z])", re.I)
_BOARD = re.compile(r"schalung|brett|bohle|board|plank|osb|sperrholz|plywood|planche|voligeo|tavol|pannell|perlina", re.I)
_MM = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s*mm", re.I)
_GRADE = re.compile(r"(?<![A-Za-z])C\s?(\d{1,2})\s?/\s?(\d{1,2})(?!\d)")
_MIN = re.compile(r"min\.?\s*(?:C\s?)?(\d+(?:[.,]\d+)?)", re.I)

SUB = {"Steel": {"de": "Stahltrapezblech", "en": "steel deck", "fr": "bac acier", "it": "lamiera grecata"},
       "Timber": {"de": "Holz", "en": "timber", "fr": "bois", "it": "legno"},
       "Structural concrete": {"de": "Beton", "en": "concrete", "fr": "béton", "it": "calcestruzzo"}}
INOX = {"de": " in Edelstahl", "en": " in stainless steel", "fr": " en inox", "it": " in acciaio inox"}
WHAT = {"thick": {"de": "Dicke", "en": "thickness", "fr": "épaisseur", "it": "spessore"},
        "grade": {"de": "Betonqualität", "en": "concrete grade", "fr": "classe de béton", "it": "classe di calcestruzzo"}}
T_OK = {
    "de": "Für {sub}{v}{inox} erlauben laut Produktdatenblättern: {lst}",
    "en": "For {sub}{v}{inox}, the product sheets allow: {lst}",
    "fr": "Pour {sub}{v}{inox}, les fiches produit autorisent : {lst}",
    "it": "Per {sub}{v}{inox} le schede prodotto ammettono: {lst}",
}
T_NO = {
    "de": "Nicht ausreichend laut Produktdatenblatt: {lst}",
    "en": "Not sufficient per their product sheets: {lst}",
    "fr": "Insuffisant selon leur fiche produit : {lst}",
    "it": "Non sufficiente secondo la scheda prodotto: {lst}",
}
T_NONE = {
    "de": "Für {sub}{v}{inox} ist in den Produktdatenblättern kein Befestiger dokumentiert. Die Datenblätter verlangen: {lst}",
    "en": "No fastener is documented for {sub}{v}{inox}. The product sheets require: {lst}",
    "fr": "Aucune fixation n'est documentée pour {sub}{v}{inox}. Les fiches produit exigent : {lst}",
    "it": "Nessun fissaggio è documentato per {sub}{v}{inox}. Le schede prodotto richiedono: {lst}",
}
T_ABOVE = {
    "de": "{v} liegt über dem Einzelwert der Maximalangabe; damit nicht eindeutig dokumentiert für: {lst}",
    "en": "{v} exceeds the per-sheet figure of the stated maximum, so it is not clearly documented for: {lst}",
    "fr": "{v} dépasse la valeur par tôle du maximum indiqué ; donc pas clairement documenté pour : {lst}",
    "it": "{v} supera il valore per lamiera del massimo indicato; quindi non chiaramente documentato per: {lst}",
}
T_NOVAL = {
    "de": "Ohne Angabe zur {w} im Produktdatenblatt: {lst}",
    "en": "No {w} given in the product sheet: {lst}",
    "fr": "Sans indication de {w} dans la fiche produit : {lst}",
    "it": "Senza indicazione di {w} nella scheda prodotto: {lst}",
}
NOT_ALU = {
    "de": "Aluminium-Trapezblech ist in den SFS-Produktdatenblättern nicht als Untergrund aufgeführt; dokumentiert sind "
    "Stahltrapezblech, Holz, Beton und Porenbeton. Bitte an den SFS Anwendungstechnik-Support wenden.",
    "en": "Aluminium decks are not listed as a substrate in the SFS product sheets; documented are steel deck, timber, "
    "concrete and aerated concrete. Please contact SFS technical support.",
    "fr": "Les bacs aluminium ne figurent pas comme support dans les fiches produit SFS ; sont documentés : bac acier, "
    "bois, béton et béton cellulaire. Veuillez contacter le support technique SFS.",
    "it": "La lamiera in alluminio non è indicata come supporto nelle schede prodotto SFS; sono documentati lamiera "
    "grecata in acciaio, legno, calcestruzzo e calcestruzzo cellulare. Rivolgersi al supporto tecnico SFS.",
}


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _fmt(x: float, lang: Lang) -> str:
    s = f"{x:g}"
    return s if lang == "en" else s.replace(".", ",")


def _loc(text: str, lang: Lang) -> str:
    """The sheet's "min. 0.7 mm" with the reader's decimal comma ("min. 0,7 mm"); C12/15 and 2×1.25 alike."""
    return text if lang == "en" else re.sub(r"(?<=\d)\.(?=\d)", ",", text)


def _substrate(q: str) -> str | None:
    hits = [s for s, rx in (("Steel", _STEEL), ("Timber", _TIMBER), ("Structural concrete", _CONCRETE)) if rx.search(q)]
    if _AERATED.search(q) or len(hits) != 1:
        return None
    return hits[0]


def deck_thickness_answer(question: str, lang: Lang) -> Draft | None:
    q = question
    if _ALU.search(q) and (_STEEL.search(q) or re.search(r"deck|dach|roof|toit|tetto|tôle|bac", q, re.I)):
        d = Draft(route="refuse", confidence="Hoch", refusal_category="not_documented")
        d.sentences.append(NOT_ALU[lang])
        return d
    sub = _substrate(q)
    if sub is None or _NOT_FASTENER.search(q) or _ONE.search(q):
        return None
    inox = bool(_STAINLESS.search(q))
    vals = [_num(m.group(1)) for m in _MM.finditer(q)]
    t: float | None = None
    grade: int | None = None
    if sub == "Steel":
        vs = [v for v in vals if 0.2 <= v <= 3.0]
        if len(vs) == 1:
            t = vs[0]
    elif not _INSUL.search(q):
        vs = [v for v in vals if (v <= 60 if sub == "Timber" else 10 <= v <= 300)]
        # a board / slab noun next to the number: "Holz 60 mm" alone may be the build-up (advisor check, 5 Dec)
        if len(vs) == 1 and (_SLAB.search(q) or (sub == "Timber" and _BOARD.search(q))):
            t = vs[0]
    if sub == "Structural concrete":
        g = _GRADE.search(q)
        grade = int(g.group(1)) if g else None
    if t is None and grade is None and not inox:
        return None
    rows = [dict(r) for r in facts._q(
        "SELECT a.*, d.title FROM product_application a JOIN docs d ON d.doc_id = a.doc_id "
        "WHERE a.substrate = ? AND d.title NOT LIKE '%Sarnafast%' ORDER BY a.family_code", (sub,))]
    if inox:
        rows = [r for r in rows if "-S-" in r["family_code"]]
    if not rows:
        return None
    # every stated limit must hold ("dalle béton C20/25 de 50 mm": grade AND slab thickness, probe 5 Dec)
    limits = [(f, v) for f, v in (("quality", grade), ("thickness", t)) if v is not None]
    fields = [f for f, _ in limits]
    ok, no, noval, above = [], [], [], []
    for r in rows:
        if not limits:  # stainless only: every row of the substrate
            ok.append(r)
            continue
        good, missing, over = True, False, False
        for f, val in limits:
            raw = r.get(f) or ""
            mn = _MIN.search(raw)
            if not mn:
                missing = True
                continue
            good = good and _num(mn.group(1)) <= val + 1e-9
            mx = re.search(r"max\.?\s*(?:\d\s*[×x]\s*)?(\d+(?:[.,]\d+)?)", raw, re.I) if sub == "Steel" else None
            # "max. 2×1.25 mm" does not say whether a single 2 mm deck is covered: quote it, do not allow it
            over = over or bool(mx and val > _num(mx.group(1)) + 1e-9)
        if not good:
            no.append(r)
        elif missing:
            noval.append(r)
        elif over:
            above.append(r)
        else:
            ok.append(r)

    d = Draft(route="template", confidence="Hoch")
    if t is not None or grade is not None:
        d.notes.append("no_buildup_question")
    v = (f" C{grade}/{_GRADE.search(q).group(2)}" if grade is not None else "") + (
        f" {_fmt(t, lang)} mm" if t is not None else "")
    fmt = dict(sub=SUB[sub][lang], v=v, inox=INOX[lang] if inox else "")

    constrained = t is not None or grade is not None

    def group(rs: list[dict], tmpl: str, **kw: str) -> None:
        if not rs:
            return
        n0 = len(d.evidence)
        for r in rs:
            d.evidence.append(_row_evidence(f"E{len(d.evidence) + 1}", r, "product_application",
                                            f"{r['family_code']} {r['substrate']}: quality {r.get('quality')}; "
                                            f"thickness {r.get('thickness')}; setting depth {r.get('setting_depth')}"))
        # the sheet's own wording of the limit next to each code ("BS-4,8 (min. 0.7 mm; max. 2×1.25 mm)")
        def lim(r: dict) -> str:
            return "; ".join(_loc((r.get(f) or "").strip(), lang) for f in fields
                             if (r.get(f) or "").strip() not in ("", "–"))
        lst = "; ".join(f"{r['family_code']} ({lim(r)})" if constrained and lim(r) else r["family_code"] for r in rs)
        txt = tmpl.format(lst=lst, **kw)
        ev = d.evidence[n0:]
        d.sentences.append(f"{txt} {' '.join(dict.fromkeys(_cite(e) for e in ev))}.")
        d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in ev], quote=" | ".join(e.text for e in ev)))

    if ok:
        group(ok, T_OK[lang], **fmt)
        group(no, T_NO[lang])
    elif no:
        group(no, T_NONE[lang], **fmt)
        d.refusal_category = "not_documented"
    elif not above:
        return None
    if above:
        group(above, T_ABOVE[lang], v=fmt["v"].strip())
        if not ok:
            d.refusal_category = "not_documented"
            d.confidence = "Mittel"
    group(noval, T_NOVAL[lang], w=WHAT["grade" if grade is not None else "thick"][lang])
    return d
