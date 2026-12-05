"""Installation path: "Drehzahl / Gerät / how to set <product>?" -> the "Recommendations for Installation" block of the
product's own sheet, parsed into fields at runtime (nothing generated, nothing copied into code).

User review / FS-009: the writer gave 1 of 4 facts (the timber speed, not the device class, battery and "no impact
tool") or refused when retrieval missed the page. The block has a fixed structure on every product sheet:
pre-drilling (hammer drill class / substrate dependent), fixing (screwdriver speed per substrate + power, or a setting
tool, or a hammer drill without rotation), "do not use an impact tool".
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.types import Claim, EvidenceItem, Lang, Slots
from ..gates.premise import PremiseResult
from ..retrieval import facts
from . import applicability
from .base import Draft
from .guards import foreign

_ASK = re.compile(r"drehzahl|rpm|u/min|tr/min|tours?[ /]*(?:par )?min|vitesse de rotation|giri|velocità di rotazione|gerät|maschine|schrauber|setzger|bohrhammer|akku|"
                  r"screwdriver|impact|visseuse|perforat|avvitatore|trapano|\btools? (?:to|for) (?:set|install)|"
                  r"wie setze|wie wird .{0,30} gesetzt|how (?:do i|to) (?:set|install|fix)|comment (?:poser|fixer)|"
                  r"come (?:posare|fissare)|installation|montage|verarbeitung|recommend|"
                  # "Can I install TIA-T25-6,3 with a normal drill?" was refused (loop round 96)
                  # (only "with a drill": "drill bit diameter" is the application table, "install on timber" too)
                  r"\bwith an? (?:\w+ )?drill\b|mit (?:einer |der |meiner )?(?:\w+ )?bohrmaschine|"
                  r"avec une (?:\w+ )?perceuse|con (?:un |il )?trapano", re.I)

_RPM = re.compile(r"(?:(Steel|Timber and Concrete|Timber|Concrete):\s*)?(\d+[–-]\d+)\s*rpm")
SUB = {
    "Steel": {"de": "Stahl", "en": "steel", "fr": "acier", "it": "acciaio"},
    "Timber": {"de": "Holz", "en": "timber", "fr": "bois", "it": "legno"},
    "Concrete": {"de": "Beton", "en": "concrete", "fr": "béton", "it": "calcestruzzo"},
    "Timber and Concrete": {"de": "Holz und Beton", "en": "timber and concrete", "fr": "bois et béton",
                            "it": "legno e calcestruzzo"},
}
_SLOT_KEY = {"steel": "Steel", "timber": "Timber", "concrete": "Concrete"}
W = {
    "rpm": {"de": "Drehzahl {v}", "en": "speed {v}", "fr": "vitesse {v}", "it": "velocità {v}"},
    "unit": {"de": "U/min", "en": "rpm", "fr": "tr/min", "it": "giri/min"},
    "cable": {"de": "Kabelschrauber min. {w} W", "en": "corded screwdriver min. {w} W",
              "fr": "visseuse filaire min. {w} W", "it": "avvitatore a filo min. {w} W"},
    "battery": {"de": "oder Akkuschrauber min. {v} V mit Akku min. {ah} Ah",
                "en": "or cordless screwdriver min. {v} V with battery min. {ah} Ah",
                "fr": "ou visseuse sans fil min. {v} V avec batterie min. {ah} Ah",
                "it": "o avvitatore a batteria min. {v} V con batteria min. {ah} Ah"},
    "no_impact": {"de": "keinen Schlagschrauber verwenden", "en": "do not use an impact tool",
                  "fr": "ne pas utiliser de visseuse à chocs", "it": "non usare avvitatori a impulsi"},
    "pre_hammer": {"de": "Vorbohren mit Bohrhammer Gewichtsklasse {kg} kg, Schlagenergie ≤ {j} J",
                   "en": "pre-drilling with a hammer drill of weight class {kg} kg, impact energy ≤ {j} J",
                   "fr": "pré-perçage au perforateur de classe {kg} kg, énergie de frappe ≤ {j} J",
                   "it": "preforatura con martello perforatore classe {kg} kg, energia d'impatto ≤ {j} J"},
    "pre_sub": {"de": "Vorbohren abhängig vom Untergrund", "en": "pre-drilling depends on the substrate",
                "fr": "pré-perçage selon le support", "it": "preforatura secondo il supporto"},
    "fix_tool": {"de": "Setzen mit {t}", "en": "fixing with {t}", "fr": "pose avec {t}", "it": "posa con {t}"},
    "fix_hammer": {"de": "Bohrhammer Gewichtsklasse {kg} kg, Schlagenergie ≤ {j} J, Schlagfunktion ohne Drehung",
                   "en": "hammer drill of weight class {kg} kg, impact energy ≤ {j} J, hammer function without rotation",
                   "fr": "perforateur de classe {kg} kg, énergie de frappe ≤ {j} J, frappe sans rotation",
                   "it": "martello perforatore classe {kg} kg, energia d'impatto ≤ {j} J, percussione senza rotazione"},
    "no_rot": {"de": "mit demselben Bohrhammer, Schlagfunktion ohne Drehung",
               "en": "with the same hammer drill, hammer function without rotation",
               "fr": "avec le même perforateur, frappe sans rotation",
               "it": "con lo stesso martello perforatore, percussione senza rotazione"},
    "or": {"de": " oder ", "en": " or ", "fr": " ou ", "it": " o "},
    "head": {"de": "Laut Produktdatenblatt {p}", "en": "Per the {p} product sheet", "fr": "Selon la fiche produit {p}",
             "it": "Secondo la scheda prodotto {p}"},
}
_HAMMER = re.compile(r"Hammer drill with weight class\s*([\d–-]+)\s*kg,\s*impact energy\s*≤\s*([\d,.]+)\s*J")
_TOOLS = re.compile(r"(?:Fixing with tool|Installation tool)\s+([A-Z][\w-]*(?:\s+or\s+[A-Z][\w-]*)*)")


def _block(text: str) -> str | None:
    i = text.find("Recommendations for Installation")
    if i < 0:
        return None
    blk = text[i:]
    j = blk.find("Tools and Accessories")
    blk = blk[:j] if j > 0 else blk
    return " ".join(ln.strip("•\t ") for ln in blk.splitlines() if ln.strip())


def _parse(blk: str) -> dict[str, Any]:
    pre, _, fix = blk.partition(" Fixing")
    f: dict[str, Any] = {}
    m = _HAMMER.search(pre)
    if m:
        f["pre_hammer"] = (m.group(1), m.group(2))
    elif "Substrate dependent" in pre:
        f["pre_sub"] = True
    t = _TOOLS.search(blk)
    if t:
        f["tools"] = [x.strip() for x in t.group(1).split(" or ")]
    m = _HAMMER.search(fix)
    if m and "without rotation" in fix:
        f["fix_hammer"] = (m.group(1), m.group(2))
    rpms = _RPM.findall(fix.split("Battery")[0])
    if rpms:
        f["rpm"] = [(s or None, v) for s, v in rpms]
    m = re.search(r"Min\.\s*(\d+)\s*W", fix)
    if m:
        f["w"] = m.group(1)
    m = re.search(r"Min\.\s*(\d+)\s*V", fix)
    a = re.search(r"Battery with min\.\s*([\d,.]+)\s*Ah", fix)
    if m and a:
        f["v"], f["ah"] = m.group(1), a.group(1)
    if "Do not use an impact tool" in fix:
        f["no_impact"] = True
    return f


def _sheet_page(fam: str) -> dict[str, Any] | None:
    for r in facts._q(
        "SELECT p.page_uid, p.doc_id, p.page_pdf, p.text, d.title FROM pages p JOIN docs d ON d.doc_id=p.doc_id "
        "WHERE d.role='core' AND d.title LIKE 'Product Sheet%' AND p.text LIKE '%Recommendations for Installation%'"
    ):
        name = (r["title"] or "").replace("Product Sheet", "").replace("System", "").replace("Sarnafast", "")
        # "<A> / <B>" titles: one sheet for two products (loop round 13: the joined key never matched <A>)
        for part in name.split("/"):
            tk = codes.key(part)
            if tk.startswith(fam) and (len(tk) == len(fam) or not tk[len(fam)].isalnum()):
                return dict(r)
    return None


def installation_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    from .tools import MACHINE

    if not _ASK.search(question) or foreign(question) or MACHINE.search(question):
        return None  # a setting-machine question is the tools path's (loop round 31)
    fams = {r.family for r in pr.resolved if r.family}
    if len(fams) != 1:
        return None
    fam = next(iter(fams))
    if sl.substrate:
        # "Quale avvitatore per DT-6,3 su lamiera?" (loop round 13): the sheet is for concrete only; its setting
        # instructions read like a yes for steel. Answer the substrate question instead (not listed + alternatives).
        subs = {applicability._slot(r["substrate"]) for r in facts._q(
            "SELECT substrate FROM product_application WHERE family_key=?", (fam,))} - {None}
        if subs and sl.substrate not in subs:
            return applicability.applicability_answer(question, sl, pr, lang, force=True)
    page = _sheet_page(fam)
    blk = _block(page["text"]) if page else None
    if not blk:
        return None
    f = _parse(blk)
    parts: list[str] = []
    if "pre_hammer" in f:
        parts.append(W["pre_hammer"][lang].format(kg=f["pre_hammer"][0], j=f["pre_hammer"][1]))
    elif f.get("pre_sub"):
        parts.append(W["pre_sub"][lang])
    if f.get("tools"):
        parts.append(W["fix_tool"][lang].format(t=W["or"][lang].join(f["tools"])))
    if "fix_hammer" in f and f["fix_hammer"] == f.get("pre_hammer"):
        parts.append(W["no_rot"][lang])  # same hammer class as for pre-drilling: only the mode differs
    elif "fix_hammer" in f:
        parts.append(W["fix_hammer"][lang].format(kg=f["fix_hammer"][0], j=f["fix_hammer"][1]))
    if f.get("rpm"):
        want = _SLOT_KEY.get(sl.substrate or "")
        rp = f["rpm"]
        # the asked substrate first ("in Holz"), the others after it
        rp = sorted(rp, key=lambda x: 0 if x[0] and want and want in x[0] else 1)
        unit = W["unit"][lang]
        vals = ", ".join(f"{SUB[s][lang]} {v} {unit}" if s else f"{v} {unit}" for s, v in rp)
        parts.append(W["rpm"][lang].format(v=vals))
    if f.get("w"):
        dev = W["cable"][lang].format(w=f["w"])
        if f.get("v"):
            dev += " " + W["battery"][lang].format(v=f["v"], ah=f["ah"])
        parts.append(dev)
    if f.get("no_impact"):
        parts.append(W["no_impact"][lang])
    if not parts:
        return None
    src = facts.source_for(page["doc_id"], page["page_pdf"], page["page_pdf"])
    ev = EvidenceItem(id="E1", kind="row", source=src, table="installation", score=1.0, text=blk,
                      row={"doc_id": page["doc_id"], "page_pdf": page["page_pdf"]})
    p = page["title"].replace("Product Sheet", "").strip()
    txt = W["head"][lang].format(p=p) + ": " + "; ".join(parts)
    d = Draft(route="template", confidence="Hoch")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
