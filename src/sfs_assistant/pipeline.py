"""answer(question) -> Result. The whole online pipeline with a per-stage trace.

normalise -> gates in parallel (G1 rules, G2 premise, G3 70B router, EN rewrite) -> route:
  refuse (grounded) | template (SQL rows) | clarify | rag (retrieve -> 8B claims)
-> verify (70B support check) -> translate claims into the question's language -> render -> post-render number check -> confidence.
"""

from __future__ import annotations

import concurrent.futures as cf
import dataclasses
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .config import FLAGS
from .core import codes
from .core import lang as langmod
from .core import slots as slotmod
from .core.types import EvidenceItem, Lang, Result, Slots, StageTrace
from .gates import llm_gate, premise, probes, rules
from .i18n import conf_line, t
from .paths import (
    applicability, availability, compat, dop, hardboard, rag, refusal, selection, template, tia, tools, unknown, warranty,
)
from .paths import accessory, clband, deck_thickness, describe, membrane_plate, sleeve_material, eta, installation, lineage, newest, pullthrough, systems
from .paths import guards
from .paths.base import Draft
from .render import render
from .retrieval import facts, search
from .verify import checks

log = logging.getLogger(__name__)
_POOL = cf.ThreadPoolExecutor(max_workers=16)
# "Combien de temps de garantie ?" (SY-112): warranty periods differ per product (10/15/20 years) -> ask which product
_WARRANTY_DURATION = re.compile(
    r"how long|how many years|wie lange|wie ?viele? jahre|combien de temps|combien d.ann[ée]es|quelle dur[ée]e|"
    r"quanto dura|quanti anni|per quanto tempo",
    re.I,
)
# "for my roof / unser Dach / mon toit / il mio tetto": the user wants a length for their own build-up
def _names(word: str, text: str) -> bool:
    """The answer names the asked word: a word starting with its first 5 letters ("Gründach" is not "Untergründe")."""
    return re.search(r"(?<![^\W\d_])" + re.escape(word.lower()[:5]), text.lower()) is not None


# roof situations an answer must name to answer ("Ist isotak für Gründach geeignet?" got a generic substrate
# sentence at High, loop round 66); checked like the other substrates in the RAG guard
_SITUATION = re.compile(r"gründach\w*|begrün\w*|green roof|végétalis\w*|tetto verde|verde pensile|photovolt\w*|\bpv\b|"
                        r"solar\w*|ballast\w*|kies\w*|gravel|gravier|ghiaia|terrass\w*|parkdeck\w*|befahrbar\w*", re.I)
_DIAMETER = re.compile(r"durchmesser|diameter|diamètre|diametro|kopf|\bhead\b|\btête\b|\btesta\b|ø", re.I)
_DECK_THICK = re.compile(r"\d\s*mm\s+(?:dicke|stärke|starke|thick|épais|spess)|(?:dicke|stärke|thickness|épaisseur|"
                         r"spessore)\s*(?:von|of|de|di)?\s*\d", re.I)
# "can I use X?" and nothing else
_BARE_USE = re.compile(r"^\W*(?:si può usare|si puo usare|posso usare|can i use|can you use|kann (?:ich|man)|"
                       r"darf (?:ich|man)|peut-on utiliser|puis-je utiliser|on peut utiliser)\s+(?:the |die |den |das |"
                       r"der |l'|la |il |le |lo )?[\w,.\-×/]+\s*(?:verwenden|benutzen|nehmen|einsetzen)?\s*\?*\s*$", re.I)
# (question words, answer words) for product properties: UV, temperature, colour, chemical resistance
_PROPERTY = [
    (re.compile(r"\buv\b|uv-|ultravio|sonnenlicht|sunlight", re.I), re.compile(r"\buv|ultravio|sonne|sun", re.I)),
    (re.compile(r"temperatur|°c|\bgrad\b|frost|kälte|cold|froid|freddo|gelo|hitze|heat|chaleur|calore", re.I),
     re.compile(r"temperat|°c|grad|frost|kälte|cold|froid|freddo|gelo|hitze|heat|chaleur|calore|schmelz|melt|fusion", re.I)),
    (re.compile(r"farbe|colou?r|couleur|colore|\bgrau\b|grey|gray|schwarz|black|noir|nero|weiß|weiss|white|blanc|bianco",
                re.I),
     re.compile(r"farb|colou?r|couleur|colore|grau|grey|gray|schwarz|black|noir|nero|weiß|weiss|white|blanc|bianco", re.I)),
    (re.compile(r"chemi|lösungsmittel|solvent|öl\b|oil\b|säure|acid", re.I),
     re.compile(r"chemi|lösungsmittel|solvent|öl\b|oil\b|säure|acid", re.I)),
]
# other makers (paths/guards.py FOREIGN names them for the template paths; this one checks RAG claims)
_BRAND = re.compile(r"hilti|würth|wuerth|rawlplug|ejot|fischer|etanco|faynot|berner|bostik|soprema|bauder|sika\b|"
                    r"makita|dewalt|festool|metabo|bosch|milwaukee", re.I)


def _substrate_dependent(pr: premise.PremiseResult) -> bool:
    """A resolved product appears in the catalogue selection tables of two or more substrates."""
    def k(c: str) -> str:
        return codes.key(c).rstrip("N")
    subs: dict[str, set[str]] = {}
    for r in facts._q("SELECT DISTINCT fastener_family, sleeve_family, substrate FROM cat_selection"):
        for col in ("fastener_family", "sleeve_family"):
            for c in (r[col] or "").split(", "):  # codes contain commas ("BS-4,8, BS-S-4,8")
                if c.strip():
                    subs.setdefault(k(c.strip()), set()).add(r["substrate"])
    return any(len(subs.get(k(x.family or x.key or ""), ())) >= 2 for x in pr.resolved)


# "Welcher Teller passt zur BS-6,1?" got the CL clarify (loop round 47): which plate does not depend on the build-up
_PLATE_ONLY = re.compile(r"welche[rnms]? (?:teller|lastverteil\w*|unterlegscheibe|scheibe)|which (?:stress )?plate|"
                         r"what (?:stress )?plate|quelle (?:plaquette|rondelle)|quale (?:piastra|rondella)", re.I)
_LEN_ASK = re.compile(r"läng|length|longueur|lunghezz|\d{2,3}\s*mm|\bcl\b|aufbau|build[- ]?up|dämm|insulation", re.I)


def _membrane_rx(m: str) -> re.Pattern[str]:
    """The asked membrane's own words (generic "waterproof membranes" in a description does not count)."""
    if m.startswith("bitum"):
        return re.compile(r"bitum|torch|flam|brenn|chalumeau|fiamma|schweißbahn", re.I)
    return re.compile(re.escape(m) + ("|fpo" if m == "tpo" else "|tpo" if m == "fpo" else ""), re.I)


_PAIRING = re.compile(r"\bmit\b|\bwith\b|\bavec\b|\bcon\b|kombin|combin|zusammen|together|ensemble|insieme|passt zu|"
                      r"\bfits?\b|va avec|va con|tülle|sleeve|douille|boccola|befestiger|fastener|schraube|screw|vis\b|vite",
                      re.I)
_ASKS_MATNO = re.compile(r"art(?:ikel)?\.?[- ]?n(?:r|o|umm?er)|mat(?:erial)?\.?[- ]?n(?:r|o|umm?er)|item (?:no|number)|"
                         r"numéro d'article|n° (?:d')?art|codice (?:articolo|materiale)|numero (?:di )?articolo", re.I)
# "FI-R-20 welche Länge?" (singular, no build-up): which length to USE, not which exist (C35 SY-042 got only the range)
_WHICH_LEN_ONE = re.compile(r"^\W*[\w,./-]+\s+(?:welche länge|which length|quelle longueur|quale lunghezza)\s*\?*\s*$|"
                            r"^\W*(?:welche länge|which length|quelle longueur|quale lunghezza)\s+(?:für|for|pour|per)\s+"
                            r"(?:die |den |das |the |la |le |l'|il )?[\w,./-]+\s*\?*\s*$", re.I)
_FOR_MY_ROOF = re.compile(
    r"\b(?:for|on)\s+(?:my|our|the)\s+(?:roof|build[- ]?up|deck)"
    r"|\b(?:für|auf)\s+(?:mein|meine|meinen|unser|unsere|unseren|das|den)\s+(?:dach|aufbau|flachdach)"
    r"|\bpour\s+(?:mon|notre|ma)\s+(?:toit|toiture|complexe)"
    r"|\bper\s+(?:il\s+)?(?:mio|nostro)\s+(?:tetto|pacchetto)",
    re.I,
)

ProgressCb = Callable[[str, dict[str, Any]], None]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class _Tracer:
    def __init__(self, cb: ProgressCb | None) -> None:
        self.trace: list[StageTrace] = []
        self.cb = cb

    def add(self, stage: str, t0: float, **info: Any) -> None:
        self.trace.append(StageTrace(stage, round((time.perf_counter() - t0) * 1000, 1), info))
        if self.cb:
            self.cb(stage, info)


def _wrote_new(old: str, new: str, surfaces: set[str]) -> bool:
    """Surfaces are the codes as typed (keyed). RP50 -> RP50n: "RP50x120n" counts as the new code, "RP50x120" not."""
    if new in surfaces:
        return True
    if new == old + "N":
        return any(sf.startswith(old) and (sf.endswith("N") or sf[len(old):len(old) + 1] == "N") for sf in surfaces)
    return False


def _supersession_notes(sups: list[dict[str, Any]], lang: Lang, asked: set[str] | None = None) -> list[str]:
    out = []
    seen = set()
    for s in sups:
        old, new = s.get("old_code"), s.get("new_code")
        if old and new and codes.key(old) == codes.key(new):
            continue  # same code (material/spec change): a bare "X replaced by X" note would be meaningless
        if old and new and asked and _wrote_new(codes.key(old), codes.key(new), asked):
            continue  # the user already wrote the new code ("RP50x120n …" got "RP50 was replaced by RP50n")
        if (old, new) in seen or len(out) >= 2:
            continue
        seen.add((old, new))
        src = facts.source_for(s["doc_id"], s.get("page")) if s.get("doc_id") else None
        cite = f" ({src.label})" if src else ""
        if old and new:
            out.append({
                "de": f"Hinweis: {old} wurde durch {new} ersetzt{cite}.",
                "en": f"Note: {old} has been replaced by {new}{cite}.",
                "fr": f"Remarque : {old} a été remplacé par {new}{cite}.",
                "it": f"Nota: {old} è stato sostituito da {new}{cite}.",
            }[lang])
        elif old and s.get("change_type") == "prune":
            out.append({
                "de": f"Hinweis: {old} ist nicht mehr im Sortiment{cite}.",
                "en": f"Note: {old} has been discontinued{cite}.",
                "fr": f"Remarque : {old} n'est plus au programme{cite}.",
                "it": f"Nota: {old} non è più a catalogo{cite}.",
            }[lang])
    return out


def _safe(fn: Callable[..., Draft | None], *args: Any) -> Draft | None:
    """Deterministic paths must never crash the answer: on a bug, log it and fall through to the next path."""
    try:
        return fn(*args)
    except Exception:
        log.exception("deterministic path %s failed", getattr(fn, "__name__", fn))
        return None


def _slot_question(qt: str, sl: Slots, pr: premise.PremiseResult, lang: Lang) -> str | None:
    if not pr.resolved and not sl.mat_nos and qt in ("compatibility", "values", "range_lookup", "matno_lookup") \
            and not (qt == "compatibility" and sl.system):  # "isotak on a green roof?" names its system (round 39)
        return t("ask_product", lang)
    if qt == "selection" and sl.build_up_mm is None:
        return t("ask_buildup", lang)
    if qt in ("selection", "values", "installation") and not sl.substrate and not sl.board:
        return t("ask_substrate", lang)
    return None


_FASTENING_WORD = re.compile(r"schraub|befestig|tülle|teller|dübel|anker|screw|fastener|sleeve|plate|anchor|"
                             r"vis(?![a-z])|douille|plaquette|cheville|fixation|vite|boccol|piastr|tassell", re.I)
_FITS_WHAT = re.compile(r"(?<![\w])(?:passt|passen|geht|fit|fits|suitable|va bene|adatt|convient|compatible|ok\?)", re.I)
_FITS_ASK = {
    "de": "Wofür soll sie passen – auf welchen Untergrund und mit welcher Tülle bzw. welchem Teller?",
    "en": "What should it fit – which substrate and which sleeve or stress plate?",
    "fr": "Pour quel usage – sur quel support et avec quelle douille ou plaquette ?",
    "it": "Per quale impiego – su quale supporto e con quale boccola o rondella?",
}
_CM = re.compile(r"(?<![\w,.])(\d{1,3}(?:[.,]\d)?)\s*cm(?![a-zA-Z])", re.I)


def _cm_to_mm(q: str) -> str:
    """'BS-6,1 in 30 cm Länge' / '20 cm Dämmung' -> mm: every table is in mm (bench PQ-005/006 got the range only)."""
    def mm(m: re.Match[str]) -> str:
        v = float(m.group(1).replace(",", ".")) * 10
        return f"{v:g} mm"
    return _CM.sub(mm, q)


def answer(question: str, *, lang_hint: str | None = None, progress: ProgressCb | None = None) -> Result:
    started = _now()
    t_start = time.perf_counter()
    tr = _Tracer(progress)
    q = _cm_to_mm(codes.clean(question))

    # ---- normalise
    t0 = time.perf_counter()
    lang: Lang = lang_hint.lower() if lang_hint and lang_hint.lower() in ("de", "en", "fr", "it") else langmod.detect(q)  # type: ignore[assignment]
    sl = slotmod.extract(q, Slots())
    qt = slotmod.qtype(q)
    tr.add("normalise", t0, lang=lang, qtype=qt, slots={k: v for k, v in sl.__dict__.items() if v})

    # ---- gates in parallel
    t0 = time.perf_counter()
    f_rewrite = _POOL.submit(rag.rewrite_en, q) if FLAGS.use_en_rewrite and lang != "en" else None
    f_ab = _POOL.submit(llm_gate.ab_scope_gate, q) if FLAGS.use_llm_gate else None
    f_filter = _POOL.submit(llm_gate.filter_gate, q) if FLAGS.use_llm_gate else None
    f_probe = _POOL.submit(probes.run_kev if FLAGS.kev_router else probes.run, q) if FLAGS.g3_router else None
    rule = rules.check(q) if FLAGS.keyword_rules else None
    pr = premise.check(q)
    sl.products = [r.key for r in pr.resolved if r.exists]
    sl.families = [r.family for r in pr.resolved if r.family]
    sl.mat_nos = codes.mat_nos(q)
    ab = f_ab.result() if f_ab else None
    probe = f_probe.result() if f_probe else None
    if probe is not None and probe.errors and not probe.category_probs:
        probe = None  # router unavailable -> deterministic gates + AB gate decide
    g3_cat, g3_p = probes.refusal_category(probe) if probe else (None, 0.0)
    g3_technical = probe is not None and probe.category[0] == "technical"
    # rule-based question type wins when it fires; the router fills in the fuzzy "general" fallback
    # not for definitions: "Was bedeutet das n bei RP50n?" became range_lookup and got the length range (loop round 47)
    if qt == "general" and probe is not None and probe.qtype[1] >= 0.7 and not slotmod._DEFINE_ANY.search(q):
        qt = probe.qtype[0]  # type: ignore[assignment]
    if qt == "range_lookup" and not pr.resolved and sl.substrate and sl.system:
        # "isotak Beton 220 mm welche Länge?" names no product: a length per substrate and system is a selection-table
        # question (loop round 77 refused it and asked "which product?")
        qt = "selection"
    try:
        fgate = f_filter.result(timeout=max(0.0, 1.5 - (time.perf_counter() - t0))) if f_filter else None
    except cf.TimeoutError:
        fgate = None  # logged-only gate: never block the answer on it
    tr.add(
        "gates", t0,
        rule=(rule.category if rule else None),
        resolved=[(r.surface, r.exists) for r in pr.resolved],
        premise=[(i.surface, i.kind) for i in pr.issues],
        ab_p_in_scope=(round(ab.p_in_scope, 3) if ab else None),
        filter_gate=(fgate.detail if fgate else None),
        g3=({k: round(v, 3) for k, v in probe.category_probs.items()} if probe else None),
        g3_qtype=(probe.qtype if probe else None),
        g3_vague=(round(probe.vague_p, 3) if probe and probe.vague_p is not None else None),
        qtype=qt,
    )

    draft: Draft | None = None
    deterministic = False
    known_product = bool(pr.resolved) or bool(sl.mat_nos and facts.by_material_no(sl.mat_nos[0]))

    # ---- route
    t0 = time.perf_counter()
    if FLAGS.use_template_path and (rule is None or rule.soft or rule.category == "off_topic"):
        # "gibt's die IG-6,0 noch? / still sold? / SPIKE twister": read from the supersession table (FR Info memos).
        # Before the refusal rules: "DT-S-6,3 bestellen möglich?" is a soft G1 hit, but the answer is "discontinued".
        draft = _safe(availability.availability_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path and FLAGS.doc_intent and rule is None:
        # "warranty on BS-6,1 – how many years?": the periods are the product's warranty files (paths/warranty.py)
        draft = _safe(warranty.warranty_answer, q, lang)
        deterministic = draft is not None
    if draft is not None:
        pass
    elif rule and rule.pattern == "site conditions":
        # weather / site safety names a domain word ("befestigen") but no document answers it (loop round 110)
        draft = refusal.refusal("off_topic", q, lang, pr)
        draft.sentences = [t("site_conditions", lang)]
        deterministic = True
    elif rule and rule.category != "off_topic" and not (rule.soft and probe is not None and g3_cat != rule.category):
        # hard rule hit, or a soft hit the G3 router confirms (or the router is unavailable)
        draft = refusal.refusal(rule.category, q, lang, pr)
        deterministic = True
    elif rule and not known_product and not g3_technical:
        # the off-topic rule only fires on "no domain word"; it refuses only if the G3 router does not
        # see a technical question
        draft = refusal.refusal("off_topic", q, lang, pr)
        deterministic = True
    elif g3_cat and not (g3_cat == "off_topic" and known_product):
        # G3 router: very confident commercial / calculation / third-party (refusal templates attach SQL facts)
        draft = refusal.refusal(g3_cat, q, lang, pr)  # type: ignore[arg-type]
        deterministic = True
    if draft is None and guards.BRAND.search(q) and (pr.resolved or _FASTENING_WORD.search(q)):
        # another manufacturer's product with an SFS product: not documented; what the SFS product IS documented with
        draft = refusal.refusal("third_party_product", q, lang, pr)
        draft.sentences = [t("foreign_combo", lang)]
        for r in pr.resolved[:1]:
            keys = {r.family or r.key, codes.strip_n(r.family or r.key)}
            rows = [dict(x) for x in facts._q(
                f"SELECT * FROM combine_with WHERE family_key IN ({','.join('?' * len(keys))}) "
                "AND partner_type IN ('fastener', 'sleeve', 'stress plate')", tuple(keys))]
            if rows:
                src = facts.source_for(rows[0]["doc_id"], rows[0].get("page"), rows[0].get("page_pdf"))
                lst = ", ".join(dict.fromkeys(x["partner_code"] for x in rows))
                draft.evidence.append(EvidenceItem(id="E1", kind="row", source=src, table="combine_with", score=1.0,
                                                   text=f"{rows[0]['family_code']} products to combine with: {lst}"))
                draft.sentences.append(t("foreign_partners", lang).format(p=rows[0]["family_code"], lst=lst)
                                       + f" ({src.label}).")
        deterministic = True
    if draft is None and FLAGS.use_template_path:
        # "Was ist das isoweld Magnetset?": the catalogue's tools list, quoted (FS-X10 flipped in the RAG writer)
        draft = _safe(accessory.accessory_answer, q, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Which plate for an EPDM membrane with isoweld?": the FI-P variant per membrane (fresh questions, 5 Dec)
        draft = _safe(membrane_plate.membrane_plate_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path and not pr.resolved and sl.build_up_mm is None:
        # "Welche Schraube für Trapezblech 0,5 mm?": the sheets' minimum deck thickness per fastener (fresh v2, 5 Dec)
        draft = _safe(deck_thickness.deck_thickness_answer, q, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Gibt es Edelstahl-Tüllen für Holz?": every sleeve sheet gives a plastic material (writer FP, fresh v3)
        draft = _safe(sleeve_material.sleeve_material_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "BS-5,5 for timber?": a size the family does not have and no document mentions -> the documented sizes
        draft = _safe(unknown.unknown_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and pr.issues and FLAGS.use_template_path:
        draft = _safe(template.premise_answer, pr, lang)
        deterministic = draft is not None
    if draft is None and sl.mat_nos and FLAGS.use_template_path:
        draft = _safe(template.matno_answer, sl.mat_nos, lang)
        deterministic = draft is not None
        if draft is not None and _FITS_WHAT.search(q) and not (sl.substrate or sl.board or len(pr.resolved) > 0):
            # "Schraube mit 2155075, passt die?" names the article but not what it should fit: identify it, then ask
            # for substrate and sleeve/plate like the SFS experts do (C37 SY-101 answered the identity only)
            draft.clarifying_question = _FITS_ASK[lang]
    if draft is None and FLAGS.use_template_path:
        # "DoP number of BS-4,8?": the product's own parsed Declaration of Performance (loop round 7)
        draft = _safe(dop.dop_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Unterschied isofast / isotak / isoweld?": the system overview (user review: the writer invented "isoweld
        # welds without drilling")
        draft = _safe(systems.systems_answer, q, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Was ist eine Klemmlänge?": the sheets' formula (loop round 24: the writer inverted it)
        draft = _safe(applicability.cl_definition, q, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "valeur d'arrachement PVC 2,0 mm isoweld ?": the isoweld pull-through table (user review, round 11)
        draft = _safe(pullthrough.pullthrough_answer, q, sl, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Drehzahl / Gerät / how to install <product>?": the sheet's installation block, parsed (FS-009, user review)
        draft = _safe(installation.installation_answer, q, sl, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "RP45 vs RP50n?": the documented supersession chain between the two codes (loop round 35)
        draft = _safe(lineage.lineage_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Unterschied BS-4,8 / BS-S-4,8?", "Is DT-4,8 stainless?": the sheets' description lines (loop round 28)
        draft = _safe(describe.describe_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "welche Bits für TIA?": the tools on the product's own sheet (loop round 10)
        draft = _safe(tools.tools_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "TIA-T25-6,3x120 with RP50 150 mm sleeve, what CL?": the sheet's combination table row (C12 SY-208)
        draft = _safe(tia.tia_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "TPR-6,3 pour épaisseur à fixer 100 mm, quelle longueur ?": the sheet's own CL band (C39 SY-156)
        draft = _safe(clband.clband_answer, q, sl, pr, lang)
        deterministic = draft is not None
    if draft is None and qt == "compatibility" and FLAGS.use_template_path:
        # two named products -> the product sheets' "products to combine with" rows (positive answers only)
        draft = _safe(compat.compat_answer, q, pr, lang)
        if draft is None and not sl.build_up_mm:
            # no sheet/overview row for the pair: a selection table that combines both (loop round 108)
            draft = _safe(selection.pair_tables_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Welche Teller passen zur IR2-4,8?": the sheet's / overview's partners of that kind (loop round 26)
        draft = _safe(compat.partners_answer, q, sl, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Wie lange halten die Befestiger laut ETA?" / "Su quali supporti vale l'ETA?": the ETA's own sections
        draft = _safe(eta.eta_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Posso forare attraverso la tulle?": FR Info 2019/008 releases it (C37 SY-045 refused)
        draft = _safe(applicability.drill_through_answer, q, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Sind lackierte Befestiger erhältlich?" / "corrosion protection per ETA?": the ETA's coating sentence (FS-X08)
        draft = _safe(applicability.corrosion_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Quali fissaggi per calcestruzzo cellulare?": the overview matrix's fasteners for that substrate (C37 SY-056)
        draft = _safe(compat.substrate_fasteners_answer, q, sl, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path and not sl.substrate:
        # "Welcher Untergrund für LBS-8,0?": the substrates on the product's sheet (loop round 62)
        draft = _safe(applicability.substrates_answer, q, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path and (
        qt in ("compatibility", "general", "installation", "matno_lookup")
        or (qt == "selection" and sl.build_up_mm is None)  # "DT-4,8 into timber deck ok?" (no build-up to select by)
    ):
        # "DT-4,8 in Holz ok?": the product sheet's Application table (substrate listed or not + alternatives)
        draft = _safe(applicability.applicability_answer, q, sl, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path and pr.resolved:
        # no product sheet: the catalogue product page's printed values (loop round 124, FB-S-T25-7,5)
        draft = _safe(applicability.catalogue_spec_answer, q, sl, pr, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path:
        # "Holzschalung 22mm, min Einschraubtiefe?": no product named -> the substrate's values per fastener
        draft = _safe(applicability.overview_answer, q, sl, pr, lang)
        deterministic = draft is not None
    if (
        draft is None and qt == "compatibility" and len(pr.resolved) < 2
        and not sl.substrate and not sl.board and not (pr.resolved and sl.membrane)
        # "Can I use isotak on a green roof?" names a system and a situation, not a pair: retrieval answers
        # or says "not documented" (loop round 39 asked for two product codes)
        and not (sl.system and not pr.resolved and not _PAIRING.search(q))
        # "Darf ich die RP50n kürzen?" names its product and no partner: not a pair question (loop round 52 asked
        # "which product?")
        # ("passt die RP50n?" still asks: a fit needs a partner)
        and not (len(pr.resolved) == 1 and not _PAIRING.search(q)
                 and not re.search(r"pass|\bfit|compatib|kombin|combin|abbin|associ", q, re.I))
    ):
        # "FI-R-20 für Bitumenbahn geeignet?" names the product and a membrane: retrieval, not "which product?"
        draft = refusal.clarify(lang, "ask_both_codes" if not pr.resolved else "ask_product")
        deterministic = True
    if draft is None and qt == "matno_lookup" and not sl.mat_nos and any(r.exists for r in pr.resolved) \
            and _ASKS_MATNO.search(q) and FLAGS.use_template_path:
        # "BS-6,1 x 300 Art.-Nr.?" (loop round 18): code -> number is the range table's row, not the writer's
        draft = _safe(template.range_answer, pr, q, sl, lang)
        deterministic = draft is not None
    if draft is None and qt == "range_lookup" and pr.resolved and FLAGS.use_template_path and not _DIAMETER.search(q):
        # (not "Welchen Durchmesser hat die RP75n?": the range table has lengths, round 69 got the length range)
        draft = _safe(template.range_answer, pr, q, sl, lang)
        deterministic = draft is not None
    if draft is None and qt in ("general", "matno_lookup") and FLAGS.use_template_path and len(q.split()) <= 4 \
            and len(pr.resolved) == 1 and pr.resolved[0].exists and pr.resolved[0].length and not sl.substrate:
        # "DT-4,8 152 mm?": a bare sized code asks for its row (the writer said "is documented in the catalogue")
        draft = _safe(template.range_answer, pr, q, sl, lang)
        deterministic = draft is not None
    if draft is None and FLAGS.use_template_path and hardboard.is_predrill_question(q, sl):
        draft = _safe(hardboard.hardboard_answer, q, sl, lang)
        deterministic = draft is not None
    if (draft is None and qt == "range_lookup" and sl.build_up_mm is not None and not sl.board and pr.resolved
            and not pr.issues and len({r.family for r in pr.resolved if r.family}) >= 2):
        # "LBS-S-T25-8,0 Länge für 150 mm mit R48-LN?" (fastener + sleeve + build-up) got an RAG answer without a
        # length (loop round 103): two named families and a build-up are a selection-table question
        qt = "selection"
    if (draft is None and qt == "compatibility" and sl.system and sl.substrate and not pr.resolved
            and FLAGS.use_template_path):
        # "Kann ich isotak auf Porenbeton verwenden?" was refused (round 103): the system's tables on that substrate
        qt = "selection"
    if (draft is None and qt == "selection" and not sl.substrate and not sl.board and pr.resolved
            and FLAGS.use_template_path):  # also without a build-up: "Welche Tülle passt zu TI-T25-6,3?" (round 18)
        # "Welche Länge DT-S-4,8 für 100 mm Aufbau mit RP50n?" (loop round 16): the named fastener's sheet lists one
        # substrate only, so it is the substrate (the answer says "auf Beton" in every row)
        only = applicability.only_substrate(pr)
        if only:
            sl = dataclasses.replace(sl, substrate=only)
    if draft is None and FLAGS.use_template_path and sl.build_up_mm is None:
        # "Für welche Dämmdicke ist die RP50x60n?": the sleeve's rows in the selection tables (loop round 86)
        draft = _safe(selection.reverse_answer, q, sl, pr, lang)
        if draft is None:
            # "RP50n auf Beton?": the fasteners the substrate's tables combine the sleeve with (loop round 113)
            draft = _safe(selection.sleeve_substrate_answer, q, sl, pr, lang)
        deterministic = draft is not None
        if draft is not None and _ASKS_MATNO.search(q):
            # "RP50x100n Materialnummer und Klemmlänge?": the range row first (loop round 87 left out the number)
            rd = _safe(template.range_answer, pr, q, sl, lang)
            if rd is not None and rd.claims:
                for e in rd.evidence:
                    old = e.id
                    e.id = "R" + old
                    for c in rd.claims:
                        c.evidence_ids = [("R" + i) if i == old else i for i in c.evidence_ids]
                draft.evidence = rd.evidence + draft.evidence
                draft.claims = rd.claims + draft.claims
                draft.sentences = rd.sentences + draft.sentences
    if draft is None and qt == "selection" and sl.substrate and FLAGS.use_template_path:
        # selection tables are read by SQL only; no LLM row picking (eval: 8B picked wrong rows -> FP)
        draft = _safe(selection.selection_answer, q, sl, pr, lang)
        if (draft is None and (sl.board or sl.substrate == "hardboard") and not pr.resolved
                and not (_PLATE_ONLY.search(q) and sl.build_up_mm is None)):
            # (not "Welchen Lastverteilteller auf harten Untergründen wie Aquapanel?": the plate does not depend on
            # the deck, C31 FS-X05 lost its answer to this question; "Hartplatte" alone is a board too, round 72)
            # "Welche Schraube für Aquapanel mit 120 mm Dämmung?" was refused (loop round 49): the board lies on a
            # deck, and the deck below decides the fastener
            draft = refusal.clarify(lang, "ask_board_deck")
        if draft is None and sl.build_up_mm is not None and len(pr.resolved) >= 2 and not pr.issues:
            # "longueur de vis BS-4,8 … avec plaquette IR-82×40 ?" (fresh questions): no selection table combines the
            # two; say so with what each one is documented with, instead of a bare "nothing found"
            pair = _safe(compat.compat_answer, q, pr, lang)
            if pair is not None and pair.refusal_category == "not_documented":
                draft = pair
        if draft is None and sl.build_up_mm is not None:
            draft = refusal.not_documented(lang)
        deterministic = draft is not None
    if (draft is None and qt in ("selection", "range_lookup") and sl.build_up_mm is not None and not sl.substrate
            and not sl.board and pr.resolved and not pr.issues and _substrate_dependent(pr)):
        # "Welche Länge FI-R-20n für 95 mm?": the build-up is known, the substrate decides the row (loop round 41
        # refused it via RAG). Only for products whose selection tables differ by substrate: a rivet sheet's length
        # formula holds on every deck (C29 SY-156 lost its answer)
        draft = refusal.clarify(lang, "ask_substrate")
        deterministic = True
    if draft is None and not pr.resolved and not sl.mat_nos and probes._DEICTIC_STRONG.search(q):
        # "Cette plaquette va avec quelle vis ?" (C35 SY-211 got the substrate/CL clarify): first which product
        draft = refusal.clarify(lang, "ask_product")
        deterministic = True
    if draft is None and qt == "selection" and not sl.substrate and sl.build_up_mm is None and not sl.board:
        draft = refusal.clarify(lang, "ask_substrate")
        draft.clarifying_question = (draft.clarifying_question or "") + " " + t("ask_buildup", lang)
        deterministic = True
    if (draft is None and qt == "selection" and not sl.substrate and not sl.board and sl.build_up_mm is not None
            and not pr.resolved):  # a named product decides the substrate itself (C16 SY-156 "TPR-6,3 pour 100 mm")
        # "Welche Schraube brauch ich für 160 mm Dämmung?": the build-up is known, the substrate decides the fastener.
        # Ask only; the writer path ended in "nothing found" + this question (user review, round 11)
        draft = refusal.clarify(lang, "ask_substrate")
        deterministic = True
    if (draft is None and _BARE_USE.match(q) and len(pr.resolved) == 1 and not sl.substrate and not sl.board
            and not sl.membrane):
        # "Si può usare l'IF240?": use it for what, on what? (C30k SY-181 went to RAG once the router's qtype changed)
        draft = refusal.clarify(lang, "ask_use_context")
        deterministic = True
    if draft is None and probe is not None and probes.is_vague(
        q, probe, known_product=known_product,
        has_context=bool(sl.substrate or sl.board or sl.system or sl.membrane or sl.families),
    ):
        # "Ist das zugelassen?", "can I use this on wood?": nothing names the product -> ask instead of guessing
        draft = refusal.clarify(lang, "ask_product")
        deterministic = True
    if (
        draft is None and not known_product and FLAGS.doc_intent
        and search.DOC_INTENT["warranty"].search(q) and _WARRANTY_DURATION.search(q)
    ):
        draft = refusal.clarify(lang, "ask_product")
        deterministic = True
    if draft is None and probe is None and not known_product and ab is not None and ab.p_in_scope < 0.15 \
            and (fgate is None or not fgate.in_scope):
        draft = refusal.refusal("off_topic", q, lang, pr)
        deterministic = True
    path = None
    if draft is not None and "availability" in draft.notes:
        path = "availability"
    elif draft is not None and draft.evidence and draft.evidence[0].table == "docs":
        path = "warranty"
    tr.add("route", t0, route=(draft.route if draft else "rag"), path=path)
    en_q: str | None = None

    gen_info: dict[str, Any] = {}
    if draft is None:
        # ---- RAG path
        t0 = time.perf_counter()
        en_q = f_rewrite.result() if f_rewrite else (q if lang == "en" else None)
        evidence, sinfo = search.search(q, en_q, pr.resolved, k=8)
        tr.add(
            "retrieve", t0, en_query=en_q, lists=sinfo, top=[e.source.label for e in evidence[:5]],
            # evidence kept in the trace for offline verifier calibration (runs stay in SFS_DERIVED_DIR)
            evidence={e.id: {"label": e.source.label, "text": e.text[:3000]} for e in evidence},
        )
        if not evidence:
            draft = refusal.not_documented(lang)
        else:
            t0 = time.perf_counter()
            hints = []
            if pr.supersessions:
                hints.append("Product changes on record: " + "; ".join(
                    f"{s.get('old_code')} -> {s.get('new_code') or s.get('change_type')} ({s.get('effective_date')})" for s in pr.supersessions[:3]))
            try:
                if FLAGS.self_consistency >= 2:
                    draft, gen_info = rag.generate_sc(q, lang, sl, evidence, hints, n=FLAGS.self_consistency)
                else:
                    draft, gen_info = rag.generate(q, lang, sl, evidence, hints)
            except Exception as exc:  # gateway failure: degrade to a safe answer, never crash
                log.warning("generation failed: %s", exc)
                gen_info = {"error": str(exc)[:200]}
                draft = refusal.not_documented(lang)
            # the writer's free-text clarifying question is replaced by a slot template (or dropped):
            # small models write odd questions; slot templates are reviewed text in 4 languages
            if draft.clarifying_question:
                gen_info["llm_cq"] = draft.clarifying_question[:160]
                draft.clarifying_question = _slot_question(qt, sl, pr, lang)
            tr.add("generate", t0, **gen_info, n_claims=len(draft.claims))

    # ---- two-part question: "Peel Rivet TPR, Bohrdurchmesser und womit setzen?" (C38 SY-076 answered the diameter
    # only): a deterministic answer that is not itself the tool list gets the product's setting tool appended
    if draft.route == "template" and deterministic and draft.claims and tools.MACHINE.search(q):
        # the diameter part is already answered; tools_answer skips any question that names a diameter
        q_tool = re.sub(r"\w*(?:durchmesser|diameter|diamètre|diametro)\w*", " ", q, flags=re.I)
        extra = _safe(tools.tools_answer, q_tool, pr, lang)
        if extra is not None and extra.claims and extra.sentences != draft.sentences:
            ren = {e.id: f"T{i + 1}" for i, e in enumerate(extra.evidence)}
            for e in extra.evidence:
                draft.evidence.append(dataclasses.replace(e, id=ren[e.id]))
            for c in extra.claims:
                c.evidence_ids = [ren.get(x, x) for x in c.evidence_ids]
                draft.claims.append(c)
            draft.sentences += extra.sentences

    # ---- newest document wins for article numbers: catalogue 2025 numbers the product sheets V3.01 (2026) replaced
    if draft.claims:
        draft = _safe(newest.apply, draft, lang) or draft

    # ---- verify
    dropped_any = False
    if draft.claims:
        t0 = time.perf_counter()
        # codes the premise check composed from the question ("DT-4,8 in 200 mm" -> DT-4,8×200) count as asked
        q_asked = slotmod.cm_to_mm(q) + " " + q + " " + " ".join(r.surface for r in pr.resolved)
        if sl.build_up_mm is not None:
            q_asked += f" {sl.build_up_mm} mm"  # a build-up the user gave as a sum of layers ("100 + 80 mm", round 83)
        rep = checks.verify(draft.claims, draft.evidence, q_asked, deterministic_source=deterministic)
        dropped_any = bool(rep.dropped)
        tr.add("verify", t0, kept=len(rep.kept), dropped=[(c.text[:60], c.checks) for c in rep.dropped], min_p=round(rep.min_p, 3))
        if draft.route == "rag":
            core_dropped = any(c.core for c in rep.dropped)
            draft.claims = rep.kept
            if sl.membrane and qt in ("compatibility", "general") and rep.kept and not any(  # general: round 99
                    _membrane_rx(sl.membrane).search(c.text) for c in rep.kept):
                # "Is TPA50n suitable for torch-applied bitumen?" got the sleeve's description at High (loop round
                # 42): a suitability answer that never mentions the asked membrane does not answer it
                tr.add("membrane_guard", time.perf_counter(), dropped=len(rep.kept))
                draft.claims = []
            other = applicability._OTHER_SUB.search(q) or _SITUATION.search(q)
            if other and draft.claims and not any(_names(other.group(0), c.text) for c in draft.claims):
                # the asked substrate (brick, glass, wood fibre …) never named in the answer: it answers another one
                tr.add("substrate_guard", time.perf_counter(), word=other.group(0), dropped=len(draft.claims))
                draft.claims = []
            prop = next(((qrx, arx) for qrx, arx in _PROPERTY if qrx.search(q)), None)
            if prop and draft.claims and not any(prop[1].search(c.text) for c in draft.claims):
                # "Ist TPA50n UV-stabilisiert?" got the sleeve's description at High (loop round 62): a property
                # question whose answer never names the property is not answered
                tr.add("property_guard", time.perf_counter(), dropped=len(draft.claims))
                draft.claims = []
            brand = _BRAND.search(q)
            if brand and draft.claims and not any(brand.group(0).lower() in c.text.lower() for c in draft.claims):
                # "Ist die BS-4,8 mit Hilti-Setzgerät kompatibel?" got the SFS tool at High (loop round 44): an answer
                # that never names the other maker says nothing about its product
                tr.add("brand_guard", time.perf_counter(), brand=brand.group(0), dropped=len(draft.claims))
                draft.claims = []
            if not draft.claims:
                cq = draft.clarifying_question
                draft = refusal.not_documented(lang)
                draft.clarifying_question = cq  # slot template only (see above)
            else:
                if core_dropped or "incomplete" in draft.notes:
                    draft.confidence = "Mittel"
                elif rep.min_p >= checks.TAU_HIGH:
                    draft.confidence = "Hoch"
                else:
                    draft.confidence = "Mittel"
                if gen_info.get("answerable") == "partial" and draft.confidence == "Hoch":
                    draft.confidence = "Mittel"
                t_c = time.perf_counter()
                conds = rag.add_conditions(draft.claims, draft.evidence, en_q)
                if conds:
                    draft.claims += conds
                    tr.add("conditions", t_c, n=len(conds), text=[c.text[:80] for c in conds])
                t1 = time.perf_counter()
                n_tr, _ = rag.translate_claims(draft.claims, lang, draft.evidence)
                if n_tr:
                    tr.add("translate", t1, n=n_tr)
        elif rep.dropped and draft.route == "template":
            # a deterministic claim failed the whitelist: something is off with the row -> do not serve it
            draft = refusal.not_documented(lang)
    elif draft.route == "rag":
        cq = draft.clarifying_question
        draft = refusal.not_documented(lang)
        draft.clarifying_question = cq

    # selection questions without a build-up thickness: answer what is documented + ask for CL.
    # Also "TPR rivet length for my roof?" (SY-014): a length asked for the user's own roof is a sizing question even
    # when typed as a length lookup; the general rule (e.g. L = CL + t + 25 mm) is fine, but the length needs the CL.
    sizing = qt == "selection" or (qt == "range_lookup" and bool(_FOR_MY_ROOF.search(q) or _WHICH_LEN_ONE.search(q)))
    # (not after "not documented: <product> is not for <substrate>" - a length for an unsuitable product is moot)
    if (
        sizing and sl.build_up_mm is None and draft.route in ("rag", "template") and not draft.clarifying_question
        and draft.refusal_category != "not_documented" and "describe" not in draft.notes
        and "no_buildup_question" not in draft.notes and "availability" not in draft.notes  # successor (round 82)
        # "TI-T25-6,3 in Beton C16/20 mit 50 mm Dicke?": the number is the deck's thickness (loop round 69)
        and not _DECK_THICK.search(q)
        and not (_PLATE_ONLY.search(q) and not _LEN_ASK.search(q))
    ):
        draft.clarifying_question = t("ask_buildup", lang)
        if qt != "selection" and draft.confidence == "Hoch":
            draft.confidence = "Mittel"  # the documented rule is certain, the user's length is not yet

    # supersession notes (cited)
    # (the availability answer already states the supersession; a second note would repeat it)
    show_notes = draft.route != "refuse" and not {"availability", "lineage"} & set(draft.notes)
    asked = {codes.key(r.surface) for r in pr.resolved}
    notes = _supersession_notes(pr.supersessions, lang, asked) if show_notes else []
    if notes:
        draft.notes_rendered = draft.notes_rendered + notes  # keep the newest-number note (paths/newest.py)

    # ---- render + post-render check
    t0 = time.perf_counter()
    text = render(draft, lang, dropped_any=dropped_any)
    allowed = q + "\n" + "\n".join(e.text for e in draft.evidence) + "\n" + "\n".join(draft.sentences) + "\n" + \
        "\n".join(draft.notes_rendered)
    ok, extra = checks.post_render_ok(text.replace(conf_line(lang, draft.confidence), ""), allowed + "\n" + (draft.clarifying_question or "") + "\n" + t("ask_buildup", lang))
    if not ok:
        log.warning("post-render check failed, extra numbers %s", extra)
        draft = refusal.not_documented(lang)
        text = render(draft, lang)
    tr.add("render", t0, post_render_ok=ok, extra=extra)

    finished = _now()
    return Result(
        question=question,
        lang=lang,
        route=draft.route,
        answer=text,
        confidence=draft.confidence,
        sources=draft.sources() if draft.claims or draft.route != "refuse" else [],
        claims=draft.claims,
        clarifying_question=draft.clarifying_question,
        refusal_category=draft.refusal_category,
        trace=tr.trace,
        started_at=started,
        finished_at=finished,
        duration_s=round(time.perf_counter() - t_start, 3),
    )
