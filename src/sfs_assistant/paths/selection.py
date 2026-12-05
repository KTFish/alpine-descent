"""Selection path: clamping length (CL = build-up thickness) + substrate -> sleeve + fastener, from the catalogue
selection tables (SQL). The LLM never reads selection tables: in eval, the 8B writer picked wrong rows.

Table semantics (checked on the source pages): rows are "CL max"; the matching row is the smallest CL max >= CL
within one table. Pre-assembled sets carry their own "CL min" per row -> match only if CL min <= CL <= CL max.
A table can continue over several pages, so tables are grouped by header, not by page.
"""

from __future__ import annotations

import dataclasses
import re
from collections import defaultdict
from typing import Any

from ..core import codes
from ..core.slots import SLEEVE_WORD
from ..core.types import Claim, Lang, Slots
from ..gates.premise import PremiseResult
from ..i18n import t
from ..retrieval import facts
from .base import Draft
from .template import _cite, _fmt_int, _row_evidence

SUBSTRATE_DE = {
    "concrete": ("Beton",),
    "timber": ("Holz",),
    "steel": ("Stahlprofiltafeln", "Stahlprofiltaflen"),
    "aerated": ("Porenbeton",),
    # the slot says "concrete" for "Bimsbeton"; _selection switches to these tables (loop round 123 got a clarify)
    "pumice": ("Bimsbeton",),
}
_PUMICE_Q = re.compile(r"bims|pumice|ponce|pomice", re.I)
SUB_NAME = {
    "pumice": {"de": "Bimsbeton", "en": "pumice concrete", "fr": "béton de ponce", "it": "calcestruzzo di pomice"},
    "concrete": {"de": "Beton", "en": "concrete", "fr": "béton", "it": "calcestruzzo"},
    "timber": {"de": "Holz", "en": "timber", "fr": "bois", "it": "legno"},
    "steel": {"de": "Stahltrapezblech", "en": "steel deck", "fr": "tôle d'acier", "it": "lamiera grecata"},
    "aerated": {"de": "Porenbeton", "en": "aerated concrete", "fr": "béton cellulaire", "it": "calcestruzzo cellulare"},
}
T = {
    "row": {
        "de": "Für CL {cl} mm auf {sub}: {combo} (Auswahltabelle bis CL {clmax} mm)",
        "en": "For CL {cl} mm on {sub}: {combo} (selection table up to CL {clmax} mm)",
        "fr": "Pour CL {cl} mm sur {sub} : {combo} (tableau de sélection jusqu'à CL {clmax} mm)",
        "it": "Per CL {cl} mm su {sub}: {combo} (tabella di selezione fino a CL {clmax} mm)",
    },
    "sleeve": {"de": "Tülle {c} (Art.-Nr. {a}, VPE {pu})", "en": "sleeve {c} (art. no. {a}, PU {pu})",
               "fr": "douille {c} (n° art. {a}, UE {pu})", "it": "boccola {c} (n. art. {a}, conf. {pu})"},
    "fastener": {"de": "Befestiger {c} (Art.-Nr. {a}, VPE {pu})", "en": "fastener {c} (art. no. {a}, PU {pu})",
                 "fr": "fixation {c} (n° art. {a}, UE {pu})", "it": "fissaggio {c} (n. art. {a}, conf. {pu})"},
    "with": {"de": " mit ", "en": " with ", "fr": " avec ", "it": " con "},
    "plate": {"de": ", Lastverteilteller {p}", "en": ", stress plate {p}", "fr": ", plaquette {p}", "it": ", rondella {p}"},
    "options": {
        "de": "Auf {sub} sind in den Auswahltabellen u. a. diese Kombinationen dokumentiert: {lst}",
        "en": "For {sub}, the selection tables document these combinations, among others: {lst}",
        "fr": "Sur {sub}, les tableaux de sélection documentent notamment ces combinaisons : {lst}",
        "it": "Su {sub}, le tabelle di selezione documentano tra l'altro queste combinazioni: {lst}",
    },
    "which": {
        "de": "Welcher Befestiger bzw. welches System (isotak® Tülle, isofast® Teller, isoweld®) soll verwendet werden?",
        "en": "Which fastener or system (isotak® sleeve, isofast® plate, isoweld®) do you want to use?",
        "fr": "Quelle fixation ou quel système (douille isotak®, plaquette isofast®, isoweld®) souhaitez-vous utiliser ?",
        "it": "Quale fissaggio o sistema (boccola isotak®, rondella isofast®, isoweld®) desidera utilizzare?",
    },
}


_WORDLIKE = {"IF", "IT", "ID", "TI", "IG", "TS"}
_KNOWN_FAM = {"TIA", "TI", "DT", "DTS", "BS", "IR", "RP", "FIR", "SBT", "SFT", "TPA", "IT", "TS", "IG", "IF", "ID", "IRD", "IR2", "IR3"}


def _hints(question: str, pr: PremiseResult) -> set[str]:
    """Fastener/sleeve family prefixes named in the question (TIA, TI, DT, DTS, RP, FIR...)."""
    hints = {codes.key(r.family or r.key) for r in pr.resolved}
    # one trailing digit: "IR2" / "IR3" are family names too ("which sleeve ... with IR2?" got BS rows, loop round 15)
    for tok in re.findall(r"\b[A-Za-z]{2,4}\d?(?:-[A-Za-z])?\b", question):
        if tok.islower() and tok.upper() in _WORDLIKE:
            continue  # "if", "it", "id", Italian "ti": words, not the IF/IT/ID/TI families
        hints.add(codes.key(tok))
    return {h for h in hints if h}

_SLEEVE_ASK = re.compile(r"tülle|sleeve|douille|boccol|hülse", re.I)


def _group_key(r: dict[str, Any]) -> tuple[Any, ...]:
    var = re.sub(r";?\s*CL min \d+ mm", "", r.get("variant") or "").strip()
    return (r["substrate"], r["fastener_family"], r["sleeve_family"], r["stress_plate"], var)


def _matches_hint(g: tuple[Any, ...], hints: set[str]) -> bool:
    fam_keys = [codes.key(x) for x in (g[1] or "", g[2] or "", g[3] or "") if x]
    for h in hints:
        for fk in fam_keys:
            # "douille RP50": the n-suffix successor RP50n is the table's family (loop round 95 said "not in tables")
            if fk == h or fk == h + "N" or fk.startswith(h) and (len(fk) == len(h) or not fk[len(h)].isalpha() or fk[len(h)] == "T" and h in ("TI", "TIA")):
                return True
    return False


def _named_in(g: tuple[Any, ...], r: Any) -> bool:
    """Does the table group contain the named product? Cells are lists ("IRD-82×40, ID-70×70, IF/IG-C-82×40"), so
    match per part; a bare name ("IRD", "IF") matches by its surface, a sized family by its key (+ "×40" suffix).
    C9d SY-061/SY-097: plate names in the question made every group fail and the answer a refusal."""
    if _matches_hint(g, {codes.key(r.family or r.key)}):
        return True
    hints = {codes.key(r.family or r.key)}
    if not any(ch.isdigit() for ch in r.surface):
        hints.add(codes.key(r.surface))
    parts = [codes.key(p) for x in (g[1], g[2], g[3]) if x for p in re.split(r",\s+|/", x) if p.strip()]
    for h in hints:
        for p in parts:
            if p == h or p.startswith(h) and (not p[len(h)].isalpha() or p[len(h)] == "X" and h[-1].isdigit()):
                return True
    return False


WHICH_FASTENER = {
    "de": "Welcher Befestiger soll verwendet werden? Für {sys} dokumentiert: {lst}.",
    "en": "Which fastener do you want to use? Documented for {sys}: {lst}.",
    "fr": "Quelle fixation souhaitez-vous utiliser ? Documentées pour {sys} : {lst}.",
    "it": "Quale fissaggio desidera utilizzare? Documentati per {sys}: {lst}.",
}


def _which(system: str | None, groups: list[tuple[Any, ...]], lang: Lang) -> str:
    """The clarify question: the system is already named -> ask for the fastener among the documented ones
    ("Which plate for isofast on steel deck?" was asked which system, loop round 20)."""
    if not system:
        return T["which"][lang]
    fams = list(dict.fromkeys(f.strip() for g in groups if g[1] for f in re.split(r",\s+", g[1]) if f.strip()))
    if not fams:
        return T["which"][lang]
    more = ", …" if len(fams) > 6 else ""
    return WHICH_FASTENER[lang].format(sys=f"{system}®", lst=", ".join(fams[:6]) + more)


def _system_ok(g: tuple[Any, ...], system: str | None) -> bool:
    if not system:
        return True
    sleeve, plate = g[2], g[3]
    if system == "isotak":
        return bool(sleeve) and not plate
    if system == "isoweld":
        return bool(plate) and "FI-P" in (plate or "")
    if system == "isofast":
        return bool(plate) and not sleeve and "FI-P" not in (plate or "")
    return True


_SHEET = re.compile(
    r"(?<![\d,.])([01][.,]\d{1,2})\s*(?:mm)?\s*(?:er\s*)?(?:dick\w*\s*)?(?:stahl|steel\s*)?(?:blech|trapez|sheet|deck|tôle|lamiera|bac)"
    # unit optional after the sheet word: a 0,xx number there is the sheet thickness ("lamiera grecata 0,75 con 140 mm")
    r"|(?:blech|trapez\w*|sheet|deck|tôle|lamiera|bac acier)\D{0,15}?([01][.,]\d{1,2})(?!\d)(?:\s*mm)?"
    # whole millimetres need the unit: "IR3-4,8 for 1 mm steel deck?" read as suitable (loop round 18)
    r"|(?<![\d,.])([12])\s*mm\s*(?:dick\w*\s*)?(?:stahl\w*|steel\s*)?(?:blech|trapez|sheet|deck|tôle|lamiera|bac)",
    re.I,
)
SHEET = {
    "de": "Mindestblechdicke laut Produktdatenblatt für Stahlblech {t} mm – ausreichend: {ok}; nicht ausreichend: {no}",
    "en": "Minimum steel sheet thickness per product sheet for {t} mm – sufficient: {ok}; not sufficient: {no}",
    "fr": "Épaisseur minimale de tôle selon la fiche produit pour {t} mm – suffisante : {ok} ; insuffisante : {no}",
    "it": "Spessore minimo della lamiera secondo la scheda prodotto per {t} mm – sufficiente: {ok}; insufficiente: {no}",
}


def _sheet_info(question: str, sl: Slots, lang: Lang) -> tuple[set[str], Draft] | None:
    """Steel sheet thickness in the question ("Welche Schraube für Trapezblech 0,63 mm?") -> the fastener families
    whose own product sheet allows it (Application table: steel, min. thickness), plus the cited statement."""
    if sl.substrate != "steel":
        return None
    m = _SHEET.search(question)
    if not m:
        return None
    t = float(next(g for g in m.groups() if g).replace(",", "."))
    from .deck_thickness import _STAINLESS

    inox = bool(_STAINLESS.search(question))
    ok, no, d = [], [], Draft(route="template", confidence="Hoch")
    allowed: set[str] = set()
    # only the fasteners of the steel selection tables (the answer is about choosing from them)
    in_tables = {codes.key(f.strip()) for (ff,) in facts._q(
        "SELECT DISTINCT fastener_family FROM cat_selection WHERE catalogue='de' AND substrate LIKE 'Stahlprofilta%'")
        for f in (ff or "").split(", ") if f.strip()}
    for r in facts._q("SELECT * FROM product_application WHERE substrate LIKE 'Steel%' ORDER BY family_code"):
        r = dict(r)
        if codes.key(r["family_code"]) not in in_tables:
            continue
        if inox and "-S-" not in r["family_code"]:
            continue  # "Quelle vis inox pour bac acier de 0,75 mm ?" listed carbon-steel screws too (fresh v3)
        mm = re.search(r"min\.\s*([\d.,]+)\s*mm", r.get("thickness") or "")
        if not mm:
            continue
        tmin = float(mm.group(1).replace(",", "."))
        ev = _row_evidence(f"S{len(d.evidence) + 1}", r, "product_application",
                           f"{r['family_code']} Application: {r['substrate']} thickness {r.get('thickness')}")
        d.evidence.append(ev)
        txt = f"{r['family_code']} (min. {_fmt_dec(tmin, lang)} mm) {_cite(ev)}"
        if tmin <= t:
            ok.append(txt)
            allowed.add(codes.key(r["family_code"]))
        else:
            no.append(txt)
    if not d.evidence:
        return None
    tt = _fmt_dec(t, lang)
    s = _drop_empty(SHEET[lang].format(t=tt, ok=", ".join(ok) or "–", no=", ".join(no) or "–"))
    d.sentences.append(s + ".")
    d.claims.append(Claim(text=_drop_empty(SHEET[lang].format(t=tt, ok=", ".join(_strip_cites(ok)) or "–",
                                                                no=", ".join(_strip_cites(no)) or "–")),
                          evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
    return allowed, d


def _drop_empty(s: str) -> str:
    """"…; nicht ausreichend: –" -> "…" (loop round 68: an empty list was printed as a dash)."""
    return re.sub(r"\s*;\s*[^;:]+:\s*–$", "", s)


def _fmt_dec(x: float, lang: Lang) -> str:
    s = f"{x:g}"
    return s if lang == "en" else s.replace(".", ",")


def _strip_cites(items: list[str]) -> list[str]:
    return [re.sub(r"\s*\([^()]*\)$", "", i) for i in items]


def _fam_allowed(g: tuple[Any, ...], allowed: set[str]) -> bool:
    fams = [codes.key(f.strip()) for f in (g[1] or "").split(", ") if f.strip()]
    return bool(fams) and all(f in allowed for f in fams)


def selection_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    sheet = _sheet_info(question, sl, lang)
    d = _selection(question, sl, pr, lang, allowed=sheet[0] if sheet else None)
    if sheet is None:
        return d
    s = sheet[1]
    if d is None or d.route not in ("template", "clarify"):
        s.clarifying_question = t("ask_buildup", lang) if sl.build_up_mm is None else None
        return s
    # the sheet statement first, then the combinations (or the question) restricted to the sufficient fasteners
    d.sentences = s.sentences + d.sentences
    d.claims = s.claims + d.claims
    d.evidence = s.evidence + d.evidence
    if d.route == "clarify":
        d.route = "template"
    return d


NOT_IN = {
    "de": "{p} ist in den Auswahltabellen für {sub} nicht enthalten, eine Länge lässt sich daraus nicht ableiten. "
          "Dort dokumentiert sind: {lst}",
    "en": "{p} is not in the selection tables for {sub}, so no length can be derived from them. Documented there: {lst}",
    "fr": "{p} ne figure pas dans les tableaux de sélection pour {sub} ; aucune longueur ne peut en être déduite. "
          "Y sont documentés : {lst}",
    "it": "{p} non è presente nelle tabelle di selezione per {sub}, quindi non se ne può ricavare una lunghezza. "
          "Vi sono documentati: {lst}",
}


def _not_in_tables(asked: str, groups: dict[tuple[Any, ...], list[dict[str, Any]]], sub: str, lang: Lang) -> Draft:
    d = Draft(route="template", confidence="Mittel", refusal_category="not_documented")
    parts, names, seen = [], [], set()
    for g, rows in groups.items():
        fam = g[1]
        if not fam or fam in seen:
            continue
        seen.add(fam)
        partner = " + ".join(x for x in (g[2], g[3]) if x)
        label = f"{fam} + {partner}" if partner else fam
        ev = _row_evidence(f"N{len(d.evidence) + 1}", rows[0], "cat_selection", f"selection table {sub}: {label}")
        d.evidence.append(ev)
        parts.append(f"{label} {_cite(ev)}")
        names.append(label)
        if len(names) >= 5:
            break
    d.sentences.append(NOT_IN[lang].format(p=asked, sub=sub, lst="; ".join(parts)) + ".")
    d.claims.append(Claim(text=NOT_IN[lang].format(p=asked, sub=sub, lst=", ".join(names)),
                          evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
    return d


def _selection(question: str, sl: Slots, pr: PremiseResult, lang: Lang, allowed: set[str] | None = None) -> Draft | None:
    if sl.substrate == "concrete" and _PUMICE_Q.search(question):
        sl = dataclasses.replace(sl, substrate="pumice")
    subs = SUBSTRATE_DE.get(sl.substrate or "")
    if not subs:
        return None
    rows = [
        dict(r)
        for r in facts._q(
            f"SELECT * FROM cat_selection WHERE catalogue='de' AND substrate IN ({','.join('?' * len(subs))}) "
            "ORDER BY page, cl_max_mm",
            subs,
        )
    ]
    if not rows:
        return None
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[_group_key(r)].append(r)
    # a named product that no selection table of this substrate contains: the tables cannot answer, do not list
    # other combinations (C9b SY-043 "MW-40-FH Teller mit BS-4,8 auf Holz?" got sleeve combinations for BS-4,8)
    named = [r for r in pr.resolved if r.family_known]
    missing = [r for r in named if not any(_named_in(g, r) for g in groups)]
    if missing:
        # expert style instead of a bare "not documented": say which fasteners the tables do contain
        # (loop round 9: a length question for a fastener that the timber tables do not contain)
        return _not_in_tables(missing[0].surface, groups, SUB_NAME[sl.substrate or "concrete"][lang], lang)
    hints = _hints(question, pr)
    # a sleeve word picks the sleeve tables when no system is named ("boccola per 180 mm su lamiera, quale?"); only
    # here, not as a global slot (it would also count as context for the vague-question check)
    # not when a product is named: "FI-R-20n Tülle mit welcher Schraube für Beton?" is an isoweld sleeve (loop round 14)
    system = sl.system or ("isotak" if SLEEVE_WORD.search(question.lower()) and not _NO_SLEEVE.search(question)
                           and not any(r.family_known for r in pr.resolved) else None)
    # two named products that no table combines: the tables say nothing about the pair (C19 SY-040 "TIA-T25-6,3 with
    # IRD-82x40 plate, fine?" got the TIA + sleeve table as if it answered)
    # (_named_in, not _matches_hint: bare "IRD" / "IF" resolve to IRD82 / IF70 and must still match "IRD-82×40" /
    # "IF/IG-C-82×40", C20 SY-061 / SY-097)
    named_r = [r for r in pr.resolved if r.family_known and r.family]
    if len({r.family for r in named_r}) >= 2 and not any(all(_named_in(g, r) for r in named_r) for g in groups):
        return None
    # prefer tables matching the MOST named products (fastener AND sleeve named -> only that table)
    score = {g: sum(1 for h in hints if _matches_hint(g, {h})) for g in groups}
    top = max(score.values(), default=0)
    named = [g for g in groups if top and score[g] == top]
    if any(_matches_hint(g, hints) for g in groups) or _hint_is_family(hints):
        cand = [g for g in named if _system_ok(g, system)]
        if not cand:
            # a bare family the tables of this substrate do not contain ("BS on concrete, 120 mm?", loop round 13):
            # say which fasteners they do contain instead of a bare refusal
            asked = sorted(h for h in hints & _KNOWN_FAM if re.search(rf"\b{h}\b", question, re.I)
                           and not any(_matches_hint(g, {h}) for g in groups))
            if asked:
                return _not_in_tables(asked[0], groups, SUB_NAME[sl.substrate or "concrete"][lang], lang)
            return None  # a family was named but no parsed table covers it -> caller points to the documents
    else:
        cand = [g for g in groups if _system_ok(g, system)]
    if allowed is not None:
        cand = [g for g in cand if _fam_allowed(g, allowed)]
    from .deck_thickness import _STAINLESS

    if _STAINLESS.search(question) and not pr.resolved:
        # "Welche Schraube für Holz bei 300 mm Aufbau in Edelstahl?" also got the carbon-steel BS-4,8 row (fresh v4)
        # per ROW: a group can hold both materials ("IR2-4,8, IR2-S-4,8"; advisor check, 5 Dec)
        inox = []
        for g in cand:
            rs = [r for r in groups[g] if "-S-" in (r.get("fastener_code") or "")]
            if rs:
                groups[g] = rs
                inox.append(g)
        if inox:
            cand = inox
    if _NO_SLEEVE.search(question):
        # "… wenn ich ohne Tülle arbeite bei 80 mm Aufbau auf Trapez?" got sleeve rows (loop round 54)
        cand = [g for g in cand if not g[2]]
    sub_name = SUB_NAME[sl.substrate or "concrete"][lang]
    d = Draft(route="template")
    n = 0

    if sl.build_up_mm is None:
        # no CL: list the documented combinations (headers) and ask for the build-up thickness
        if re.search(r"vormontiert|pre-?assembled|prémont|premontat", question, re.I):
            # "Gibt es für Holz eine vormontierte Kombination?": only the tables that contain sets
            cand = [g for g in cand if any("/" in (r.get("fastener_code") or "") for r in groups[g])]
        if not cand:
            return None
        if _MAXCL.search(question) and len(cand) <= 6:
            # "What's the maximum clamping length for BS-4,8 + RP50n on steel?" asked for the build-up (loop round
            # 53): the last row of each selection table is the largest documented CL
            for g in cand:
                top = max(groups[g], key=lambda x: x["cl_max_mm"] or 0)
                n += 1
                ev = _row_evidence(f"E{n}", top, "cat_selection", _row_text(top))
                d.evidence.append(ev)
                txt = MAXCL[lang].format(combo=_combo_header(g, lang), cl=_fmt_dec(top["cl_max_mm"], lang),
                                         row=_combo_row(top, lang))
                d.sentences.append(f"{txt} {_cite(ev)}.")
                d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
            d.confidence = "Hoch"
            d.notes.append("no_buildup_question")
            return d
        if len(cand) > 6:
            d = Draft(route="clarify", confidence="Mittel")
            d.clarifying_question = _which(system, [g for g in cand], lang) + " " + {
                "de": "Und wie dick ist der Dachaufbau (Klemmlänge CL in mm)?",
                "en": "And how thick is the roof build-up (clamping length CL in mm)?",
                "fr": "Et quelle est l'épaisseur du complexe (longueur de serrage CL en mm) ?",
                "it": "E qual è lo spessore del pacchetto (lunghezza di serraggio CL in mm)?",
            }[lang]
            return d
        parts, plain = [], []
        for g in cand[:6]:
            r0 = groups[g][0]
            n += 1
            ev = _row_evidence(f"E{n}", r0, "cat_selection", _header_text(g))
            d.evidence.append(ev)
            parts.append(f"{_combo_header(g, lang)} {_cite(ev)}")
            plain.append(_combo_header(g, lang))
        txt = T["options"][lang].format(sub=sub_name, lst="; ".join(parts)) + "."
        d.sentences.append(txt)
        # the claim is checked without the inline citations: their years/pages ("2025, S. 178") are not row values
        # and failed the number whitelist (FS-X01 became "not documented")
        claim_txt = T["options"][lang].format(sub=sub_name, lst="; ".join(plain)) + "."
        d.claims.append(Claim(text=claim_txt, evidence_ids=[e.id for e in d.evidence],
                              quote=" | ".join(e.text for e in d.evidence)))
        d.confidence = "Mittel"
        return d

    cl = sl.build_up_mm
    if SLEEVE_WORD.search(question.lower()) and not _NO_SLEEVE.search(question):
        # "Welche Tülle passt zur BS-4,8x80 bei 150 mm?" also got the plate tables, which have no sleeve (round 88)
        cand = [g for g in cand if g[2]] or cand
    # a fastener named with its length: its own row, not the table's default length (round 88 asked BS-4,8x80 and
    # got the BS-4,8x70 row)
    own = {codes.key(r.surface) for r in pr.resolved if r.exists and re.search(r"[x×X]\s?\d{2,3}", r.surface)}
    # fasteners only: a plate is named with its size ("IR-82x40") and is not a fastener row (C34 SY-013 got a
    # "the requested IR-82x40 is not the combination" sentence next to the row that uses it)
    fast_keys = {codes.key(p) for g in cand for r in groups[g] for p in (r.get("fastener_code") or "").split("/")}
    own &= fast_keys

    def fits(r: dict[str, Any]) -> bool:
        cmax = r["cl_max_mm"]
        if cmax is None or cmax < cl:
            return False
        m = re.search(r"CL min (\d+) mm", r.get("variant") or "")
        return not (m and int(m.group(1)) > cl)

    hits = []
    for g in cand:
        rows_g = sorted(groups[g], key=lambda x: x["cl_max_mm"] or 0)
        ordered = [r for r in rows_g if fits(r)]
        # a row covers (previous row's CL, its CL]: "RP50x330n + BS-4,8x100 up to CL 385" is not a CL 300 answer
        # (round 89); the named fastener's row counts only when the asked CL lies in its own range
        lower = {id(r): max((x["cl_max_mm"] for x in rows_g if x["cl_max_mm"] is not None and x["cl_max_mm"] < (r["cl_max_mm"] or 0)),
                            default=None) for r in ordered}
        mine = [r for r in ordered if own & {codes.key(p) for p in (r.get("fastener_code") or "").split("/")}
                and (lower[id(r)] is None or lower[id(r)] < cl)]
        best = (mine or ordered or [None])[0]
        if best:
            hits.append((g, best))
    # loose vs pre-assembled: honour the user's wording; by default prefer loose combinations
    ql = question.lower()
    want_set = bool(re.search(r"vormontiert|pre-?assembled|prémont|premontat|\bset\b", ql))
    want_loose = bool(re.search(r"\blose\b|\bloose\b|non prémont|sciolt", ql))
    is_set = lambda r: "/" in (r.get("fastener_code") or "")  # noqa: E731
    if want_set:
        hits = [h for h in hits if is_set(h[1])] or hits
    elif want_loose or any(not is_set(r) for _, r in hits):
        hits = [h for h in hits if not is_set(h[1])] or hits
    if not hits:
        # "Porenbeton 200 mm Dämmung isofast" was refused (loop round 77): every candidate table ends below the asked
        # CL; say where each one ends, which is what the documents do say
        tops = [(g, max(groups[g], key=lambda x: x["cl_max_mm"] or 0)) for g in cand[:4]]
        if not cand or len(cand) > 4 or any((t["cl_max_mm"] or 0) >= cl for _, t in tops):
            return None
        for g, t in tops:
            n += 1
            ev = _row_evidence(f"E{n}", t, "cat_selection", _row_text(t))
            d.evidence.append(ev)
            txt = BEYOND[lang].format(cl=cl, sub=sub_name, combo=_combo_header(g, lang),
                                      clmax=_fmt_dec(t["cl_max_mm"], lang))
            d.sentences.append(f"{txt} {_cite(ev)}.")
            d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
        d.confidence = "Hoch"
        d.notes.append("no_buildup_question")
        return d
    if len(hits) > 4:
        # too many documented options: do not dump tables, ask which fastener/system
        d = Draft(route="clarify", confidence="Mittel")
        d.clarifying_question = _which(system, [g for g, _ in hits], lang)
        return d
    for g, r in hits:
        n += 1
        combo = _combo_row(r, lang)
        txt = T["row"][lang].format(cl=cl, sub=sub_name, combo=combo, clmax=r["cl_max_mm"])
        if "/" in (r.get("fastener_code") or ""):
            txt = re.sub(r"\s\([^()]*CL[^()]*\d+ mm\)$", "", txt)
        ev = _row_evidence(f"E{n}", r, "cat_selection", _row_text(r))
        d.evidence.append(ev)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    used = {codes.key(p) for _, r in hits for p in (r.get("fastener_code") or "").split("/")}
    asked = [x.surface for x in pr.resolved if codes.key(x.surface) in own]
    if own and not own & used and asked and d.evidence:
        # the named fastener is not the table's row for this CL: say so instead of silently swapping it (round 89)
        txt = NOT_OWN[lang].format(f=asked[0], cl=cl)
        d.sentences.append(txt + ".")
        d.claims.append(Claim(text=txt, evidence_ids=[d.evidence[0].id], quote=d.evidence[0].text))
    if all("/" in (r.get("fastener_code") or "") for _, r in hits):
        fam = hits[0][0][1] or ""
        pg = facts._q(
            "SELECT p.doc_id, p.page_printed AS page, p.page_pdf FROM pages p JOIN docs d ON d.doc_id=p.doc_id WHERE d.role='core' "
            "AND d.title LIKE ? AND p.text LIKE '%Combination table%Clamping length%' "
            "ORDER BY length(p.text) - length(replace(p.text, 'Clamping length', '')) DESC LIMIT 1",
            (f"%{fam}%",),
        )
        loose = _tia_loose(cl, lang, n + 1) if fam.upper().startswith("TIA") else None
        if loose:
            # FS-X09: the expert answer is the loose TIA + sleeve combination from the product sheet's table, not
            # only a pointer to it. Name it, next to the pre-assembled set.
            ev, txt = loose
            d.evidence.append(ev)
            d.sentences.append(f"{txt} ({ev.source.label}).")
            d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
        elif pg:
            src = facts.source_for(pg[0]["doc_id"], pg[0]["page"], pg[0]["page_pdf"])
            d.sentences.append(POINTER[lang].format(cite=f"({src.label})"))
    d.confidence = "Hoch" if len(hits) == 1 else "Mittel"
    # several rows: ask which fastener/system, unless all rows share the sleeve/plate and only differ by the fastener
    # variant (carbon vs stainless steel): then both rows are the answer ("IR2-4,8x100 für 80 mm auf Stahl?")
    same_sleeve = len({(g[2], g[3]) for g, _ in hits}) == 1
    # the fastener named and a sleeve asked for, every row a sleeve row of that fastener: the rows are the answer,
    # "which fastener or system?" asks for what the question already says (loop round 122, TI-T25-6,3 + "Tülle")
    one_fast = len({g[1] for g, _ in hits}) == 1 and all(g[2] for g, _ in hits) and \
        any(_matches_hint(hits[0][0], {codes.key(r.family or r.key)}) for r in pr.resolved if r.family_known) and \
        bool(_SLEEVE_ASK.search(question))
    if len(hits) > 1 and not same_sleeve and not one_fast:
        d.clarifying_question = T["which"][lang]
    return d


NOT_OWN = {
    "de": "Die angefragte {f} ist in diesen Auswahltabellen nicht die Kombination für CL {cl} mm",
    "en": "The requested {f} is not the combination listed for CL {cl} mm in these selection tables",
    "fr": "La {f} demandée n'est pas la combinaison indiquée pour CL {cl} mm dans ces tableaux de sélection",
    "it": "La {f} richiesta non è la combinazione indicata per CL {cl} mm in queste tabelle di selezione",
}

_NO_SLEEVE = re.compile(r"\b(?:ohne|without|sans|senza)\s+(?:\w+\s+)?(?:tülle|sleeve|douille|boccol)", re.I)

# the largest / smallest documented clamping length of a combination
BEYOND = {
    "de": "Nicht dokumentiert für CL {cl} mm: Die Auswahltabelle {combo} auf {sub} reicht nur bis CL {clmax} mm",
    "en": "Not documented for CL {cl} mm: the selection table {combo} on {sub} only goes up to CL {clmax} mm",
    "fr": "Non documenté pour CL {cl} mm : le tableau de sélection {combo} sur {sub} ne va que jusqu'à CL {clmax} mm",
    "it": "Non documentato per CL {cl} mm: la tabella di selezione {combo} su {sub} arriva solo fino a CL {clmax} mm",
}
_MAXCL = re.compile(r"(?:max\w*|größte\w*|grösste\w*|höchste\w*|longest|largest|plus grande|massim\w*)\W+(?:\w+\W+)?"
                    r"(?:klemmlänge|clamping length|cl\b|longueur de serrage|lunghezza di serraggio)|"
                    r"(?:klemmlänge|clamping length|longueur de serrage|lunghezza di serraggio)\W+(?:max\w*|massim\w*)|"
                    r"bis zu welcher (?:klemmlänge|cl\b)|up to (?:what|which) (?:clamping length|cl\b)", re.I)
MAXCL = {
    "de": "{combo}: größte in der Auswahltabelle dokumentierte Klemmlänge CL {cl} mm ({row})",
    "en": "{combo}: largest clamping length documented in the selection table CL {cl} mm ({row})",
    "fr": "{combo} : plus grande longueur de serrage documentée dans le tableau de sélection CL {cl} mm ({row})",
    "it": "{combo}: massima lunghezza di serraggio documentata nella tabella di selezione CL {cl} mm ({row})",
}


def _hint_is_family(hints: set[str]) -> bool:
    """True if a hint looks like a fastener/sleeve family prefix the user named (e.g. 'TIA')."""
    return any(h in _KNOWN_FAM for h in hints)


SET = {
    "de": "vormontiertes Set {c} (Art.-Nr. {a}, VPE {pu}) für CL {lo}–{hi} mm",
    "en": "pre-assembled set {c} (art. no. {a}, PU {pu}) for CL {lo}–{hi} mm",
    "fr": "kit prémonté {c} (n° art. {a}, UE {pu}) pour CL {lo}–{hi} mm",
    "it": "set premontato {c} (n. art. {a}, conf. {pu}) per CL {lo}–{hi} mm",
}
POINTER = {
    "de": "Weitere (lose) Kombinationen enthält die Kombinationstabelle {cite}.",
    "en": "Further (loose) combinations are listed in the combination table {cite}.",
    "fr": "D'autres combinaisons (non prémontées) figurent dans le tableau de combinaison {cite}.",
    "it": "Ulteriori combinazioni (non premontate) sono riportate nella tabella di combinazione {cite}.",
}


LOOSE = {
    "de": "Lose Kombination: TIA-T25-6,3×{L} (Art.-Nr. {a}, VPE {pu}) mit Tülle {st} in {s} mm Länge, Klemmlänge CL {lo}–{hi} mm",
    "en": "Loose combination: TIA-T25-6,3×{L} (art. no. {a}, PU {pu}) with sleeve {st}, length {s} mm, clamping length CL {lo}–{hi} mm",
    "fr": "Combinaison non prémontée : TIA-T25-6,3×{L} (n° art. {a}, UE {pu}) avec douille {st} de {s} mm, longueur de serrage CL {lo}–{hi} mm",
    "it": "Combinazione non premontata: TIA-T25-6,3×{L} (n. art. {a}, conf. {pu}) con boccola {st} da {s} mm, lunghezza di serraggio CL {lo}–{hi} mm",
}


def _tia_loose(cl: float, lang: Lang, n: int) -> tuple[Any, str] | None:
    """The shortest TIA whose combination-table band holds the CL strictly above its lower end (sleeve fully
    compressed at CL min), from the TIA product sheet's own table (paths/tia.py parse). None if nothing fits."""
    from ..core.types import EvidenceItem
    from .tia import _table, _tia_lengths

    lens = _tia_lengths()
    best = None
    for st, s, pairs, doc_id, page in _table():
        for i, (lo, hi) in enumerate(pairs):
            if lo < cl <= hi and (best is None or (lens[i], s) < (best[0], best[2])):
                best = (lens[i], st, s, lo, hi, doc_id, page)
    if not best:
        return None
    L, st, s, lo, hi, doc_id, page = best
    art = facts._q("SELECT material_no AS art_no, pu FROM product_range WHERE family_key LIKE 'TIAT25%' AND valid=1 AND length_mm=? "
                   "LIMIT 1", (L,))
    if not art or not art[0]["art_no"]:
        return None
    src = facts.source_for(doc_id, page, page)
    ev = EvidenceItem(
        id=f"E{n}", kind="row", source=src, table="tia_combination", score=1.0,
        text=f"TIA-T25-6,3 Combination table: sleeve {st} length {s} mm: TIA-T25-6,3×{L} clamping length CL min. {lo} "
             f"max. {hi} mm. Product range: TIA-T25-6,3×{L} material no. {art[0]['art_no']}, PU {art[0]['pu']}",
        row={"doc_id": doc_id, "page_pdf": page},
    )
    txt = LOOSE[lang].format(L=L, a=art[0]["art_no"], pu=_fmt_int(art[0]["pu"], lang), st=st.replace(", ", "/"),
                             s=s, lo=lo, hi=hi)
    return ev, txt


def _combo_row(r: dict[str, Any], lang: Lang) -> str:
    if "/" in (r.get("fastener_code") or ""):
        m = re.search(r"CL min (\d+) mm", r.get("variant") or "")
        if not m:  # CL min unknown: never print a placeholder
            return SET[lang].split(" für ")[0].split(" for ")[0].split(" pour ")[0].split(" per ")[0].format(
                c=r["fastener_code"], a=r.get("fastener_art") or "–", pu=_fmt_int(r.get("fastener_pu"), lang))
        return SET[lang].format(c=r["fastener_code"], a=r.get("fastener_art") or "–", pu=_fmt_int(r.get("fastener_pu"), lang),
                                lo=m.group(1) if m else "?", hi=r["cl_max_mm"])
    parts = []
    if r.get("sleeve_code"):
        parts.append(T["sleeve"][lang].format(c=r["sleeve_code"], a=r.get("sleeve_art") or "–", pu=_fmt_int(r.get("sleeve_pu"), lang)))
    if r.get("fastener_code"):
        parts.append(T["fastener"][lang].format(c=r["fastener_code"], a=r.get("fastener_art") or "–", pu=_fmt_int(r.get("fastener_pu"), lang)))
    s = T["with"][lang].join(parts)
    if r.get("stress_plate"):
        s += T["plate"][lang].format(p=r["stress_plate"])
    return s


# ---- reverse lookup: "Für welche Dämmdicke ist die RP50x60n?" (loop round 86 refused it): a sleeve of a given length
# is a row of the selection tables; its CL column says up to which build-up it is listed, per fastener
_REV_ASK = re.compile(r"klemmlänge|aufbau|dämmdicke|dämmstärke|dämmung|build[- ]?up|clamping|insulation|\bcl\b|"
                      r"épaisseur|isolant|complexe|spessore|isolamento|pacchetto|serrage|serraggio|"
                      # "Welche Schraube für RP50x100n auf Beton?": the sleeve's own rows name the fastener (round 87)
                      r"schraube|befestiger|screw|fastener|\bvis\b|fixation|\bvite\b|fissaggio", re.I)
REV = {
    "de": "{code} auf {sub} ({var}): {lst}",
    "en": "{code} on {sub} ({var}): {lst}",
    "fr": "{code} sur {sub} ({var}) : {lst}",
    "it": "{code} su {sub} ({var}): {lst}",
}
REV_ITEM = {
    "de": "mit {f} bis CL {cl} mm", "en": "with {f} up to CL {cl} mm",
    "fr": "avec {f} jusqu'à CL {cl} mm", "it": "con {f} fino a CL {cl} mm",
}
_SUB_OF = {v: k for k, vs in SUBSTRATE_DE.items() for v in vs}

SLEEVE_SUB = {
    "de": "Laut Auswahltabellen für {sub} wird {s} mit diesen Befestigern kombiniert: {lst}",
    "en": "Per the selection tables for {sub}, {s} is combined with these fasteners: {lst}",
    "fr": "Selon les tableaux de sélection pour {sub}, {s} se combine avec ces fixations : {lst}",
    "it": "Secondo le tabelle di selezione per {sub}, {s} si combina con questi fissaggi: {lst}",
}
SLEEVE_SUB_NO = {
    "de": "Nicht dokumentiert: Die Auswahltabellen für {sub} enthalten {s} nicht",
    "en": "Not documented: the selection tables for {sub} do not contain {s}",
    "fr": "Non documenté : les tableaux de sélection pour {sub} ne contiennent pas {s}",
    "it": "Non documentato: le tabelle di selezione per {sub} non contengono {s}",
}
SLEEVE_SUB_LENS = {"de": "; dort geführte Längen: {lst}", "en": "; lengths listed there: {lst}",
                   "fr": " ; longueurs indiquées : {lst}", "it": "; lunghezze indicate: {lst}"}
_SLEEVE_SUB_X = re.compile(r"montier|install|setz|bohr|drill|wie\b|how\b|comment\b|come\b|länge|length|longueur|"
                           r"lunghezza|wert|value|valeur|valore|temperatur|abstand|distance", re.I)


def sleeve_substrate_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    """A sleeve family and a substrate, nothing else ("RP50n auf Beton?" got an RAG product description,
    "RP50x100n auf Beton?" a refusal; loop round 113): the fasteners the substrate's tables combine it with."""
    if (sl.build_up_mm is not None or sl.substrate not in SUB_NAME or pr.issues or len(pr.resolved) != 1
            or _SLEEVE_SUB_X.search(question) or len(question) > 80):
        return None
    r0 = pr.resolved[0]
    fam = codes.strip_n(codes.key(r0.family or r0.surface))
    rows = [dict(r) for r in facts._q("SELECT * FROM cat_selection WHERE catalogue='de' AND sleeve_family IS NOT NULL")]
    mine = [r for r in rows if codes.strip_n(codes.key(r["sleeve_family"] or "")) == fam]
    if not mine:
        return None
    on = [r for r in mine if _SUB_OF.get(r["substrate"]) == sl.substrate]
    exact = [r for r in on if codes.key(r["sleeve_code"] or "") == codes.key(r0.surface)]
    fam_on = on
    if r0.exists and re.search(r"[x×X]\s?\d{2,3}", r0.surface):
        on = exact  # "RP50x100n": that length's rows only (none -> not documented below)
    sub = SUB_NAME[sl.substrate][lang]
    d = Draft(route="template", confidence="Hoch")
    if not on:
        if sl.substrate not in {_SUB_OF.get(r["substrate"]) for r in rows}:
            return None
        txt = SLEEVE_SUB_NO[lang].format(sub=sub, s=r0.surface)
        d.confidence = "Mittel"
        if fam_on:
            # the length is missing, the family is not: name the lengths the tables do list (loop round 121)
            def _len(c: str) -> int:
                m = re.search(r"[x×X]\s?(\d+)", c or "")
                return int(m.group(1)) if m else 0
            lens = sorted(dict.fromkeys(r["sleeve_code"] for r in fam_on if r["sleeve_code"]), key=_len)
            ev = _row_evidence("E1", fam_on[0], "cat_selection", f"{sub}: " + ", ".join(lens))
            d.evidence.append(ev)
            txt += SLEEVE_SUB_LENS[lang].format(lst=", ".join(lens))
            d.sentences.append(f"{txt} {_cite(ev)}.")
            d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
            d.refusal_category = "not_documented"
            return d
        d.sentences.append(txt + ".")
        d.claims.append(Claim(text=txt, evidence_ids=[], quote=""))
        d.refusal_category = "not_documented"
        return d
    by_fam: dict[str, dict[str, Any]] = {}
    for r in on:
        if r["fastener_family"]:
            by_fam.setdefault(r["fastener_family"], r)  # first table that names the fastener
    parts, plain = [], []
    for fam_f, r in list(by_fam.items())[:6]:
        ev = _row_evidence(f"E{len(d.evidence) + 1}", r, "cat_selection", _header_text(_group_key(r)))
        d.evidence.append(ev)
        parts.append(f"{fam_f} {_cite(ev)}")
        plain.append(fam_f)
    txt = SLEEVE_SUB[lang].format(sub=sub, s=r0.surface, lst=", ".join(parts))
    d.sentences.append(txt + ".")
    d.claims.append(Claim(text=SLEEVE_SUB[lang].format(sub=sub, s=r0.surface, lst=", ".join(plain)),
                          evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
    return d


def reverse_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    if sl.build_up_mm is not None or pr.issues or not _REV_ASK.search(question):
        return None
    exact = [r for r in pr.resolved if r.exists]
    keys = {codes.key(r.surface) for r in exact}
    rows = [dict(r) for r in facts._q("SELECT * FROM cat_selection WHERE catalogue='de' AND sleeve_code IS NOT NULL")]
    sleeve = [r for r in rows if codes.key(r["sleeve_code"] or "") in keys]
    if not sleeve or len({codes.key(r["sleeve_code"]) for r in sleeve}) != 1:
        return None
    # a named fastener with its length narrows the rows ("RP50x100n mit BS-4,8x70")
    fast = [r for r in sleeve if any(codes.key(r["fastener_code"] or "").endswith(k) or k in
                                     codes.key(r["fastener_code"] or "") for k in keys - {codes.key(sleeve[0]["sleeve_code"])})]
    sleeve = fast or sleeve
    if sl.substrate:
        sleeve = [r for r in sleeve if _SUB_OF.get(r["substrate"]) == sl.substrate]
    sleeve = [r for r in sleeve if _SUB_OF.get(r["substrate"])]
    if not sleeve:
        return None
    by: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for r in sleeve:
        by[(r["substrate"], r["page"], r.get("variant") or "")].append(r)
    if len(by) > 6:
        # every substrate named the sleeve: the loose tables, one per substrate (round 86 "RP50x60n" has 13 tables)
        loose = {k: v for k, v in by.items() if k[2] == "lose"}
        first: dict[str, tuple[Any, ...]] = {}
        for k in loose:
            first.setdefault(k[0], k)
        by = {k: loose[k] for k in first.values()}
        if not by or len(by) > 6:
            return None
    d = Draft(route="template", confidence="Hoch")
    for n, ((sub, _page, var), grp) in enumerate(by.items(), 1):
        grp = sorted(grp, key=lambda x: x["cl_max_mm"] or 0)
        top: dict[str, Any] = {}
        for r in grp:  # sorted by CL: the last row of a fastener is the largest CL it is listed for
            top[(r["fastener_code"] or "").split("/")[-1]] = r["cl_max_mm"]
        items = [REV_ITEM[lang].format(f=f, cl=_fmt_dec(c, lang)) for f, c in top.items()]
        ev = _row_evidence(f"E{n}", grp[-1], "cat_selection", " || ".join(_row_text(r) for r in grp))
        d.evidence.append(ev)
        txt = REV[lang].format(code=grp[0]["sleeve_code"], sub=SUB_NAME[_SUB_OF[sub]][lang],
                               var=", ".join(_VARIANT.get(v.strip(), {}).get(lang, v.strip())
                                            for v in var.replace(";", ",").split(",") if v.strip()),
                               lst=", ".join(items))
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    d.notes.append("no_buildup_question")
    return d


def _row_text(r: dict[str, Any]) -> str:
    return (
        f"{r['substrate']} | {r.get('fastener_family')} | {r.get('stress_plate') or ''} | {r.get('sleeve_family') or ''} | "
        f"{r.get('variant') or ''} | CL max {r['cl_max_mm']} mm | sleeve {r.get('sleeve_code') or ''} PU {r.get('sleeve_pu') or ''} "
        f"art {r.get('sleeve_art') or ''} | fastener {r.get('fastener_code') or ''} PU {r.get('fastener_pu') or ''} "
        f"art {r.get('fastener_art') or ''}"
    )


PAIR_TABLES = {  # not "PAIR": pair_answer below has its own (C35 SY-149 KeyError: the later one won)
    "de": "Die Auswahltabellen kombinieren {a} mit {b}: {lst}",
    "en": "The selection tables combine {a} with {b}: {lst}",
    "fr": "Les tableaux de sélection combinent {a} avec {b} : {lst}",
    "it": "Le tabelle di selezione combinano {a} con {b}: {lst}",
}


def pair_tables_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    """Two named products that one selection table combines ("TI-T25-6,3 mit FI-P-16,0?" got an RAG product
    description, loop round 108). Positive answers only: a pair no table combines falls through as before."""
    named = list({r.family: r for r in pr.resolved if r.family_known and r.family}.values())
    if len(named) != 2 or pr.issues:
        return None
    from .compat import _NOT_PAIR

    if _NOT_PAIR.search(question):
        # "Hilti Dübel statt DT-4,8 mit den RP50n Tüllen?" (C35 SY-149): a substitute, not the named pair
        return None
    rows = [dict(r) for r in facts._q("SELECT * FROM cat_selection WHERE catalogue='de' ORDER BY page, cl_max_mm")]
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if _SUB_OF.get(r["substrate"]):
            groups[_group_key(r)].append(r)
    both = [g for g in groups if all(_named_in(g, r) for r in named)]
    if not both:
        return None
    d = Draft(route="template", confidence="Hoch")
    parts, plain = [], []
    for g in both[:4]:
        r0 = groups[g][0]
        ev = _row_evidence(f"E{len(d.evidence) + 1}", r0, "cat_selection", _header_text(g))
        d.evidence.append(ev)
        sub = SUB_NAME[_SUB_OF[r0["substrate"]]][lang]
        parts.append(f"{_combo_header(g, lang)} – {sub} {_cite(ev)}")
        plain.append(f"{_combo_header(g, lang)} – {sub}")
    txt = PAIR_TABLES[lang].format(a=named[0].surface, b=named[1].surface, lst="; ".join(parts))
    d.sentences.append(txt + ".")
    d.claims.append(Claim(text=PAIR_TABLES[lang].format(a=named[0].surface, b=named[1].surface, lst="; ".join(plain)),
                          evidence_ids=[e.id for e in d.evidence], quote=" | ".join(e.text for e in d.evidence)))
    d.notes.append("no_buildup_question")
    return d


def _header_text(g: tuple[Any, ...]) -> str:
    return f"{g[0]} | fastener {g[1]} | sleeve {g[2] or '-'} | stress plate {g[3] or '-'} | {g[4]}"


def _combo_header(g: tuple[Any, ...], lang: Lang) -> str:
    bits = [g[1]]
    if g[2]:
        bits.append(g[2])
    if g[3]:
        bits.append(g[3])
    head = " + ".join(b for b in bits if b)
    var = ", ".join(_VARIANT.get(v.strip(), {}).get(lang, v.strip()) for v in (g[4] or "").replace(";", ",").split(",") if v.strip())
    return f"{head} ({var})" if var else head


# table variant words (German catalogue) in the answer language
_VARIANT = {
    "vormontiert": {"de": "vormontiert", "en": "pre-assembled", "fr": "prémonté", "it": "premontato"},
    "magaziniert": {"de": "magaziniert", "en": "collated", "fr": "en bande", "it": "in nastro"},
    "lose": {"de": "lose", "en": "loose", "fr": "en vrac", "it": "sciolto"},
    # loop round 17: German words inside French answers ("en vrac; Kohlenstoffstahl")
    "Kohlenstoffstahl": {"de": "Kohlenstoffstahl", "en": "carbon steel", "fr": "acier au carbone", "it": "acciaio al carbonio"},
    "Edelstahl": {"de": "Edelstahl", "en": "stainless steel", "fr": "acier inoxydable", "it": "acciaio inossidabile"},
    "vormontiert auf Anfrage": {"de": "vormontiert auf Anfrage", "en": "pre-assembled on request",
                                "fr": "prémonté sur demande", "it": "premontato su richiesta"},
}


PAIR = {
    "de": "Auf {sub} ist dokumentiert: {combo} (Auswahltabelle bis CL {clmax} mm)",
    "en": "Documented on {sub}: {combo} (selection table up to CL {clmax} mm)",
    "fr": "Documenté sur {sub} : {combo} (tableau de sélection jusqu'à CL {clmax} mm)",
    "it": "Documentato su {sub}: {combo} (tabella di selezione fino a CL {clmax} mm)",
}
_SUB_KEY = {v: k for k, vs in SUBSTRATE_DE.items() for v in vs}


def pair_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    """One product with a length + another family: the selection rows that combine exactly that product with the
    family ("Welche Länge TIA für RP50x150n?" -> the pre-assembled set row of the catalogue with its CL range).
    Only rows that contain both are reported; nothing found -> None (caller goes on, nothing is claimed)."""
    sized = [r for r in pr.resolved if r.exists and r.length is not None]
    fams = [r for r in pr.resolved if r.length is None and r.family]
    # a generic partner word with a substrate also counts ("Quale vite per la boccola RP50x210n su calcestruzzo?")
    generic = bool(sl.substrate) and bool(re.search(
        r"schraube|befestiger|\bscrews?\b|fasteners?|\bvis\b|fixation|\bvit[ei]\b|fissaggi|tülle|sleeve|douille|boccol",
        question, re.I))
    if len(sized) != 1 or len(fams) > 1 or (not fams and not generic):
        return None
    s_key = codes.strip_n(sized[0].key)
    f_key = codes.strip_n(codes.key(fams[0].family or fams[0].key)) if fams else ""
    rows = []
    for r in facts._q("SELECT * FROM cat_selection WHERE catalogue='de' ORDER BY cl_max_mm"):
        r = dict(r)
        sleeve, fast = codes.strip_n(codes.key(r.get("sleeve_code") or "")), codes.key(r.get("fastener_code") or "")
        fam_keys = [codes.strip_n(codes.key(x)) for x in (r.get("fastener_family"), r.get("sleeve_family"), r.get("stress_plate")) if x]
        has_sized = sleeve == s_key or codes.strip_n(fast.split("/")[-1]) == s_key
        has_fam = any(k.startswith(f_key) for k in fam_keys) if f_key else True
        if has_sized and has_fam:
            if sl.substrate and _SUB_KEY.get(r["substrate"]) != sl.substrate:
                continue
            rows.append(r)
    if sl.build_up_mm is not None:
        # a build-up selects the row whose CL range covers it (sets: CL min … CL max; loose rows: up to CL max)
        def covers(r: dict[str, Any]) -> bool:
            m = re.search(r"CL min (\d+) mm", r.get("variant") or "")
            return (r["cl_max_mm"] or 0) >= sl.build_up_mm and (not m or int(m.group(1)) <= sl.build_up_mm)
        rows = [r for r in rows if covers(r)]
    seen: set[str] = set()
    rows = [r for r in rows if not (r["fastener_code"] in seen or seen.add(r["fastener_code"]))]  # type: ignore[func-returns-value]
    if not rows:
        return None
    d = Draft(route="template", confidence="Hoch" if len(rows) == 1 else "Mittel")
    if len(rows) > 1 and sl.build_up_mm is None:
        d.clarifying_question = t("ask_buildup", lang)
    for n, r in enumerate(rows[:4], 1):
        sub = SUB_NAME.get(_SUB_KEY.get(r["substrate"], ""), {}).get(lang, r["substrate"])
        txt = PAIR[lang].format(sub=sub, combo=_combo_row(r, lang), clmax=r["cl_max_mm"])
        if "/" in (r.get("fastener_code") or ""):
            txt = re.sub(r"\s\([^()]*CL[^()]*\d+ mm\)$", "", txt)
        ev = _row_evidence(f"E{n}", r, "cat_selection", _row_text(r))
        d.evidence.append(ev)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
