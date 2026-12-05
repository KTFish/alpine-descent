"""Systems path: "difference isofast / isotak / isoweld?", "was ist isotak?" -> the System and Product Overview.

User review (round 11): the writer said "isoweld welds the membrane to the substrate without drilling" (wrong) and
cited a hardboard sheet. The overview page defines each system: seam or field fastening (page header) and its
components by kind (system matrix table: full metallic system with stress plates, sleeve system with sleeves or
sleeve + stress plate). Both are read at runtime; nothing about the systems is written in code.
"""

from __future__ import annotations

import re
from typing import Any

from ..core.types import Claim, EvidenceItem, Lang
from ..retrieval import facts
from .base import Draft
from .guards import foreign

SYSTEMS = ("isofast", "isotak", "isoweld")
_DEFINE = re.compile(r"unterschied|difference|différence|differenz|was (?:ist|sind|bedeutet)|what (?:is|are|does)|"
                     r"qu'est|c'est quoi|cos'è|cosa (?:è|sono)|erklär|explain|expli|spiega|\bvs\.?\b|versus|vergleich|"
                     r"compar|confront|welches system|which system|quel système|quale sistema", re.I)
FASTENING = {
    "seam": {"de": "Nahtbefestigungssystem", "en": "seam fastening system", "fr": "système de fixation en lisière",
             "it": "sistema di fissaggio in sormonto"},
    "field": {"de": "Feldbefestigungssystem", "en": "field fastening system",
              "fr": "système de fixation en partie courante", "it": "sistema di fissaggio in campo"},
}
KIND = {
    "Full metallic system / Stress plate": {"de": "Vollmetall-System mit Lastverteiltellern",
                                            "en": "full metallic system with stress plates",
                                            "fr": "système tout métal avec plaquettes",
                                            "it": "sistema interamente metallico con piastre"},
    "Sleeve system / Sleeve": {"de": "Tüllensystem mit Tüllen", "en": "sleeve system with sleeves",
                               "fr": "système à douilles", "it": "sistema a boccole"},
    "Sleeve system / Sleeve + stress plate": {"de": "Tülle + Lastverteilteller", "en": "sleeve + stress plate",
                                              "fr": "douille + plaquette", "it": "boccola + piastra"},
}
HEAD = {"de": "{s}: {f}", "en": "{s}: {f}", "fr": "{s} : {f}", "it": "{s}: {f}"}
# one system: only "what is <system>?" itself, not "what is the <system> magnet set / what are Cdyn for <system>"
# (C16 FS-X10, SY-153 got the overview as a confident answer)
_WHAT_IS = re.compile(r"(?:was (?:ist|sind|bedeutet)|what (?:is|are)|qu'est[- ]ce que|c'est quoi|cos'è|cosa (?:è|sono)|"
                      r"erklär\w*|explain|expliqu\w*|spiega\w*)\s+(?:mir\s+|me\s+)?(?:das |der |die |the |an? |l'|le |la |"
                      r"il |lo )?(?:système |sistema |system )?(?:sfs[- ])?(isofast|isotak|isoweld)®?(?:[- ]?(?:system|système|sistema))?\s*(?:[?.!,;]|$|"
                      r"und\b|and\b|et\b|e\b|genau|exactly|exactement|esattamente)", re.I)


def _page() -> dict[str, Any] | None:
    rows = facts._q("SELECT doc_id, page, page_pdf FROM system_matrix LIMIT 1")
    if not rows:
        return None
    r = dict(rows[0])
    t = facts._q("SELECT text FROM pages WHERE doc_id=? AND page_pdf=?", (r["doc_id"], r["page_pdf"]))
    r["text"] = t[0]["text"] if t else ""
    return r


def systems_answer(question: str, lang: Lang) -> Draft | None:
    low = question.lower()
    asked = [s for s in SYSTEMS if s in low]
    if not asked or not _DEFINE.search(question) or foreign(question):
        return None
    if len(asked) == 1 and not _WHAT_IS.search(question):
        return None
    page = _page()
    if not page:
        return None
    # "isofast® Seam fastening system isotak® Seam fastening system isoweld® Field fastening system" (page header)
    head = {m.group(1).lower(): m.group(2).lower()
            for m in re.finditer(r"(isofast|isotak|isoweld)®?\s*\n?\s*(Seam|Field) fastening system", page["text"], re.I)}
    src = facts.source_for(page["doc_id"], page["page"], page["page_pdf"])
    d = Draft(route="template", confidence="Hoch")
    for n, s in enumerate(asked, 1):
        # grouped here, not with group_concat: its "," separator splits codes like "<plate>-6,8"
        kinds_d: dict[str, list[str]] = {}
        for r in facts._q("SELECT kind, component_code FROM system_matrix WHERE system=? ORDER BY kind, id", (s,)):
            lst = kinds_d.setdefault(r["kind"], [])
            if r["component_code"] not in lst:
                lst.append(r["component_code"])
        kinds = [{"kind": k, "comps": " | ".join(v), "list": v} for k, v in kinds_d.items()]
        if not kinds or s not in head:
            return None  # partial knowledge: let the other paths decide
        parts = []
        for k in kinds:
            comps = k["list"]
            label = KIND.get(k["kind"], {}).get(lang)
            if not label:
                return None
            more = ", …" if len(comps) > 4 else ""
            parts.append(f"{label} ({', '.join(comps[:4])}{more})")
        txt = HEAD[lang].format(s=f"{s}®", f=FASTENING[head[s]][lang]) + "; " + "; ".join(parts)
        ev = EvidenceItem(id=f"E{n}", kind="row", source=src, table="system_matrix", score=1.0,
                          text=f"{s}® {head[s]} fastening system | " + " | ".join(f"{k['kind']}: {k['comps']}" for k in kinds),
                          row={"doc_id": page["doc_id"], "page": page["page"]})
        d.evidence.append(ev)
        d.sentences.append(f"{txt} ({src.label}).")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
