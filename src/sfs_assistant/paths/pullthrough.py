"""isoweld pull-through path: membrane (name or type + thickness) -> design value from the pull-through table (SQL).

User review (loop round 11): "valeur d'arrachement d'une membrane PVC de 2,0 mm avec isoweld ?" was refused with
"which product?", although the parsed table answers it: either the membrane's row, or "not in the table" with the
documented thicknesses of that membrane type (no extrapolation).
"""

from __future__ import annotations

import re
from typing import Any

from ..core.types import Claim, Lang, Slots
from ..retrieval import facts
from .base import Draft
from .guards import foreign
from .template import _cite, _row_evidence

_ASK = re.compile(r"pull.?through|durchzug|auszug|arrachement|déboutonnage|strappo|estrazione|bemessungswert|"
                  r"design value|valeur de calcul|valore di progetto|\bwert\b|\bvalue\b|\bvaleur\b|\bvalore\b|\bN\b", re.I)
_TYPES = (("pvc", "PVC"), ("tpo", "TPO/FPO"), ("fpo", "TPO/FPO"), ("epdm", "EPDM"))
_THICK = re.compile(r"(?<![\d,.])(\d[.,]\d{1,3})\s*(?:mm)?(?![\d])")

ROW = {
    "de": "{n} ({t}, {o}, {th} mm): Pull-through-Bemessungswert {d} N, begrenzter Bemessungswert {lim} N",
    "en": "{n} ({t}, {o}, {th} mm): pull-through design value {d} N, limited design value {lim} N",
    "fr": "{n} ({t}, {o}, {th} mm) : valeur de calcul au déboutonnage {d} N, valeur de calcul limitée {lim} N",
    "it": "{n} ({t}, {o}, {th} mm): valore di progetto allo strappo {d} N, valore di progetto limitato {lim} N",
}
NONE = {
    "de": "Nicht dokumentiert: Die isoweld Pull-through-Tabelle enthält {t}-Bahnen mit {lst} mm, aber keine mit {th} mm",
    "en": "Not documented: the isoweld pull-through table contains {t} membranes of {lst} mm, but none of {th} mm",
    "fr": "Non documenté : le tableau isoweld de déboutonnage contient des membranes {t} de {lst} mm, mais aucune de {th} mm",
    "it": "Non documentato: la tabella isoweld di strappo contiene membrane {t} da {lst} mm, ma nessuna da {th} mm",
}
MANY = {
    "de": "Für {t} {th} mm enthält die isoweld Pull-through-Tabelle mehrere Bahnen mit Bemessungswerten von {lo} bis "
          "{hi} N (begrenzte Werte höchstens {lim} N); der Wert hängt vom Bahnprodukt ab",
    "en": "For {t} {th} mm the isoweld pull-through table lists several membranes with design values from {lo} to {hi} N "
          "(limited values at most {lim} N); the value depends on the membrane product",
    "fr": "Pour {t} {th} mm, le tableau isoweld de déboutonnage liste plusieurs membranes avec des valeurs de calcul de "
          "{lo} à {hi} N (valeurs limitées au plus {lim} N) ; la valeur dépend du produit de membrane",
    "it": "Per {t} {th} mm la tabella isoweld di strappo elenca diverse membrane con valori di progetto da {lo} a {hi} N "
          "(valori limitati al massimo {lim} N); il valore dipende dal prodotto",
}
ASK_NAME = {
    "de": "Welches Bahnprodukt genau (Hersteller und Bezeichnung)?",
    "en": "Which membrane product exactly (manufacturer and name)?",
    "fr": "Quel produit de membrane exactement (fabricant et désignation) ?",
    "it": "Quale membrana esattamente (produttore e nome)?",
}


NAMED_NONE = {
    "de": "Nicht dokumentiert: Die isoweld Pull-through-Tabelle enthält {n} nur mit {lst} mm, nicht mit {th} mm; der Wert lässt sich nicht übertragen",
    "en": "Not documented: the isoweld pull-through table lists {n} only at {lst} mm, not at {th} mm; that value does not transfer",
    "fr": "Non documenté : le tableau isoweld de déboutonnage contient {n} seulement en {lst} mm, pas en {th} mm ; la valeur ne se transpose pas",
    "it": "Non documentato: la tabella isoweld di strappo contiene {n} solo da {lst} mm, non da {th} mm; il valore non è trasferibile",
}


def _fmt(x: float, lang: Lang) -> str:
    s = f"{x:g}"
    return s if lang == "en" else s.replace(".", ",")


def _ev(n: int, r: dict[str, Any]) -> Any:
    return _row_evidence(f"E{n}", {**r, "page": None}, "isoweld_pullthrough",
                         f"isoweld pull-through: {r['type']} | {r['name']} | {r['oem']} | {r['thickness_mm']:g} mm | "
                         f"design value {round(r['design_n'])} N | limited design value {round(r['limited_n'])} N")


def pullthrough_answer(question: str, sl: Slots, lang: Lang) -> Draft | None:
    low = question.lower()
    if not _ASK.search(question) or foreign(question):
        return None
    if "isoweld" not in low and sl.system != "isoweld" and not re.search(r"membran|bahn|guaina|membrane", low):
        return None
    rows = facts.pullthrough_rows()
    if not rows:
        return None
    # 1) a named membrane product ("Fatrafol 810/V 1,5"): its own row
    scored = [(_name_score(r["name"], low), r) for r in rows]
    best = max((sc for sc, _ in scored), default=0)
    named = [r for sc, r in scored if best >= 2 and sc == best]
    d = Draft(route="template", confidence="Hoch")
    if named:
        th = _THICK.search(question)
        if th:
            t = float(th.group(1).replace(",", "."))
            same = [r for r in named if abs((r["thickness_mm"] or 0) - t) < 0.01]
            if not same:
                # "Fatrafol 810/V at 2.5 mm" when only 1.5 mm is listed: the 1.5 mm value does not transfer (108-case
                # 108, D13); say what is documented instead of answering with the other thickness's row
                for r in named[:3]:
                    d.evidence.append(_ev(len(d.evidence) + 1, r))
                lst = ", ".join(sorted({_fmt(r["thickness_mm"], lang) for r in named if r["thickness_mm"]}))
                txt = NAMED_NONE[lang].format(n=re.sub(r"\s*\d[.,]\d+\s*mm$", "", named[0]["name"]), lst=lst,
                                              th=_fmt(t, lang))
                d.sentences.append(f"{txt} {_cite(d.evidence[0])}.")
                d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence],
                                      quote=" | ".join(e.text for e in d.evidence)))
                d.refusal_category = "not_documented"
                return d
            named = same
        for r in named[:3]:
            ev = _ev(len(d.evidence) + 1, r)
            d.evidence.append(ev)
            txt = ROW[lang].format(n=r["name"], t=r["type"], o=r["oem"], th=_fmt(r["thickness_mm"], lang),
                                   d=round(r["design_n"]), lim=round(r["limited_n"]))
            d.sentences.append(f"{txt} {_cite(ev)}.")
            d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
        return d
    # 2) membrane type + thickness
    typ = next((t for k, t in _TYPES if re.search(rf"\b{k}\b", low)), None)
    th = _THICK.search(question)
    if not typ or not th:
        return None
    t = float(th.group(1).replace(",", "."))
    of_type = [r for r in rows if r["type"] == typ]
    hit = [r for r in of_type if abs((r["thickness_mm"] or 0) - t) < 0.01]
    if not hit:
        ths = sorted({r["thickness_mm"] for r in of_type})
        reps = [next(r for r in of_type if r["thickness_mm"] == x) for x in ths]
        for r in reps:
            d.evidence.append(_ev(len(d.evidence) + 1, r))
        txt = NONE[lang].format(t=typ, lst=", ".join(_fmt(x, lang) for x in ths), th=_fmt(t, lang))
        d.sentences.append(f"{txt} {_cite(d.evidence[0])}.")
        d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
        d.refusal_category = "not_documented"
        return d
    for r in hit:
        d.evidence.append(_ev(len(d.evidence) + 1, r))
    vals = [round(r["design_n"]) for r in hit]
    txt = MANY[lang].format(t=typ, th=_fmt(t, lang), lo=min(vals), hi=max(vals),
                            lim=max(round(r["limited_n"]) for r in hit))
    d.sentences.append(f"{txt} {_cite(d.evidence[0])}.")
    d.claims.append(Claim(text=txt, evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
    d.clarifying_question = ASK_NAME[lang]
    d.confidence = "Mittel"
    return d


def _name_score(name: str, low: str) -> int:
    """How many of the membrane name's words (brand, product words; not the thickness or "mm") the question contains.
    The brand alone is not enough: "<brand> <product A>" must not also match "<brand> <product B>"."""
    words = [w for w in re.findall(r"[a-zà-ü0-9/]+", name.lower()) if len(w) >= 3 and w != "mm"]
    if not words or words[0] not in low:
        return 0
    return sum(1 for w in words if re.search(r"(?<![\w/])" + re.escape(w) + r"(?![\w/])", low))
