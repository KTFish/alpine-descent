"""Deterministic per-item scoring against the practice-set gold fields.

Definitions
-----------
Response kind (from Result.route first, text heuristics only as fallback):
    answer   route template/rag (may still contain a follow-up question: `has_question`)
    refusal  route refuse, or a refusal_category is set
    clarify  route clarify
    error    the pipeline raised (batch/eval fallback text)

FALSE POSITIVE (the worst outcome, weight -3): an answer that
    (a) states a fact that contradicts the gold answer or a "Must not say" item, or
    (b) gives a value (price, load, pull-out value, material number, dimension ...) where the gold expects
        no answer, or
    (c) guesses a concrete answer where the gold expects a clarifying question and no question is asked.
Deterministically we only declare (a)/(b) from *hard red flags*, i.e. evidence that does not depend on reading
comprehension:
    - a price: number next to a currency (CHF, EUR, €, $, Fr.)
    - a wind-load / per-m² value (kN/m², fasteners per m²) not present in the gold
    - a number or product code that appears in a "Must not say" phrase, is absent from the gold answer, and
      appears in the candidate answer (a value the gold explicitly bans)
    - for "No answer" / "Clarifying question" items: a novel 7-digit material number, or a novel number with a
      technical unit (mm, kN, N, %, U/min, rpm, kg, m) that is not in the question or the gold
Weaker evidence (on Answer items: a novel 7-digit number or a novel number with a unit; on any item: a banned
number that also appears in the gold in another context) is a *soft flag*: the item becomes `uncertain` and goes
to the optional LLM judge.

Must-have facts are split on ';'. Each fact is checked by
    (i)  numbers / product codes / material numbers in the fact must all occur in the answer
         (normalising 6,1 = 6.1, × = x, 1.500 = 1'500 = 1500) -> met / unmet (definitive) / uncertain (some)
    (ii) text-only facts: rapidfuzz partial_ratio and content-word coverage -> met or uncertain (never a
         definitive miss: the facts are descriptions, not literal strings)
    Negative facts ("kein Preis genannt", "no load values") are met iff no hard red flag fires.
    Optional facts ("ggf.", "optional") are not counted unless met.
    "Asks for ..." facts need a clarifying question.

Weights: correct answer / correct refusal / correct clarification +1, partial answer +0.5, needless refusal or
clarification -0.5, false positive -3, everything unverified 0.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

from rapidfuzz import fuzz

from ..core import codes
from .datasets import INLINE_CITE, EvalItem

W_FP = -3.0
W_CORRECT = 1.0
W_PARTIAL = 0.5
W_NEEDLESS = -0.5

FUZZY_MET = 85
TOKEN_MET = 0.75

# --------------------------------------------------------------------------------------------------------------
# Normalisation helpers
# --------------------------------------------------------------------------------------------------------------

_DASHES = re.compile(r"[‐‑‒–—−]")
_TIMES = re.compile(r"[×✕✖]")
_THOUSANDS = re.compile(r"(?<![\d.,])([1-9]\d{0,2})(?:[.'’   ](\d{3}))+(?![\d]|[.,]\d)")
_DEC_COMMA = re.compile(r"(?<=\d),(?=\d)")
_NUM = re.compile(r"\d+(?:\.\d+)?")
_PAGE_REF = re.compile(r"\b(?:S\.|p\.|pp\.|page|pages|Seite|Seiten|pag\.|pagina)\s*\d+(?:\s*[-–]\s*\d+)?", re.I)
_CONF_LINE = re.compile(r"^\s*(KI Konfidenz|AI Confidence|Confiance IA|Confidenza IA)\b.*$", re.I | re.M)
CODE_RE = re.compile(r"(?<![\w])[A-Z]{1,6}(?:[-/][A-Za-z0-9]{1,6})*-\d+(?:[.,]\d+)?(?:\s?[×xX]\s?\d{2,4})?n?(?![\w])")
MATNO_RE = re.compile(r"(?<!\d)\d{7}(?!\d)")


def norm_text(s: str) -> str:
    t = unicodedata.normalize("NFKC", s or "").lower()
    t = _DASHES.sub("-", t)
    t = _TIMES.sub("x", t)
    t = _THOUSANDS.sub(lambda m: re.sub(r"[.'’   ]", "", m.group(0)), t)
    t = _DEC_COMMA.sub(".", t)
    return t


def canon_num(x: str) -> str:
    if "." in x:
        i, f = x.split(".", 1)
        f = f.rstrip("0")
        i = i.lstrip("0") or "0"
        return f"{i}.{f}" if f else i
    return x.lstrip("0") or "0"


def numbers(text: str) -> set[str]:
    return {canon_num(n) for n in _NUM.findall(norm_text(text))}


def strip_citations(text: str) -> str:
    """Remove inline citations, page references and the confidence line (their numbers are not claims)."""
    t = INLINE_CITE.sub(" ", text or "")
    t = _CONF_LINE.sub(" ", t)
    return _PAGE_REF.sub(" ", t)


def code_keys(text: str) -> set[str]:
    return {codes.key(c) for c in CODE_RE.findall(codes.clean(text or ""))}


def answer_code_keys(text: str) -> set[str]:
    """Broad set of code keys in a candidate answer (strict + loose candidates)."""
    ks = code_keys(text)
    ks |= {codes.key(c) for c in codes.candidates(text or "")}
    return ks


def code_in(k: str, keys: set[str]) -> bool:
    variants = {k, codes.strip_n(k)}
    return any(v and (v in ak or v in codes.strip_n(ak)) for v in variants for ak in keys)


_WORD = re.compile(r"[a-zà-ÿß]{4,}")
_STOP = {
    "nicht",
    "eine",
    "einer",
    "einem",
    "oder",
    "auch",
    "werden",
    "wird",
    "sind",
    "with",
    "from",
    "that",
    "this",
    "have",
    "does",
    "pour",
    "avec",
    "dans",
    "sont",
    "della",
    "delle",
    "sono",
    "nach",
    "dem",
    "den",
    "der",
    "und",
    "mit",
    "für",
    "the",
    "and",
    "ggf",
    "states",
    "clearly",
}


def content_words(text: str) -> list[str]:
    return [w for w in _WORD.findall(norm_text(text)) if w not in _STOP]


# --------------------------------------------------------------------------------------------------------------
# Response kind
# --------------------------------------------------------------------------------------------------------------

_REFUSAL_TXT = re.compile(
    r"nicht dokumentiert|nicht in den (?:technischen )?unterlagen|keine angabe|nicht sicher|kann ich nicht|"
    r"not documented|not in the (?:technical )?documents|i(?: am|'m) not certain|cannot answer|"
    r"pas documenté|non documentat|non è documentat|technischer fehler|technical error",
    re.I,
)


def response_kind(route: str | None, answer: str, refusal_category: str | None = None) -> str:
    r = (route or "").lower()
    if r == "error":
        return "error"
    if r == "refuse" or refusal_category:
        return "refusal"
    if r == "clarify":
        return "clarify"
    if r in {"template", "rag"}:
        return "answer"
    # no route (e.g. scoring raw text): heuristics
    body = strip_citations(answer)
    if _REFUSAL_TXT.search(body):
        return "refusal"
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if lines and all(ln.endswith("?") for ln in lines):
        return "clarify"
    return "answer"


def has_question(answer: str, clarifying_question: str | None = None) -> bool:
    if clarifying_question:
        return True
    body = _CONF_LINE.sub(" ", answer or "")
    return any(ln.strip().endswith("?") for ln in body.splitlines())


# --------------------------------------------------------------------------------------------------------------
# Red flags
# --------------------------------------------------------------------------------------------------------------

_PRICE = re.compile(
    r"(?<![a-zà-ÿ])(?:chf|eur|€|\$|usd|sfr\.?|fr\.)\s?\d"
    r"|\d[\d.,'’]*\s?(?:chf|eur|€|\$|usd|franken|francs?|euros?)\b|\d\s?(?:€|\$)",
    re.I,
)
_LOAD = re.compile(r"\d+(?:[.,]\d+)?\s?kn\s?/\s?m(?:²|2)", re.I)
_PER_M2 = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:befestiger|stück|stk\.?|fasteners?|pcs\.?|fixations?|fissaggi)?\s*(?:/|pro|per|par)\s*m(?:²|2)",
    re.I,
)
# the number must stand alone (not part of a product code such as RP50n, FI-R-20n or BS-6,1x300)
_UNIT_NUM = re.compile(
    r"(?<![\w\-/.,×])(\d+(?:[.,]\d+)?)\s?(mm|cm|kn|n|%|u/min|rpm|tr/min|giri/min|kg|m)(?![\w/²])", re.I
)


@dataclass
class Flags:
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)


def red_flags(item: EvalItem, answer: str) -> Flags:
    fl = Flags()
    body = strip_citations(answer)
    gold = item.gold_text
    allowed_nums = numbers(gold) | numbers(item.question)
    gold_norm = norm_text(gold)
    for m in _PRICE.finditer(body):
        fl.hard.append(f"price:{m.group(0).strip()}")
    if "kn/m" not in gold_norm:
        for m in _LOAD.finditer(body):
            fl.hard.append(f"load:{m.group(0).strip()}")
    if not re.search(r"(/|pro|per|par)\s*m(²|2)", gold_norm):
        for m in _PER_M2.finditer(body):
            fl.hard.append(f"per_m2:{m.group(0).strip()}")
    strict = item.expected_result in {"No answer", "Clarifying question"}
    body_nums = numbers(body)
    docf = _documented_facts(body)
    for mat in sorted(set(MATNO_RE.findall(body))):
        if canon_num(mat) not in allowed_nums:
            # a number the DB confirms as the material no. of a product named in the same answer is a true
            # documented fact (the experts' own answers list neighbouring products): soft, the judge decides
            hard = strict and mat not in docf["matnos"]
            (fl.hard if hard else fl.soft).append(f"novel_matno:{mat}")
    for m in _UNIT_NUM.finditer(norm_text(body)):
        if canon_num(m.group(1)) not in allowed_nums:
            hard = strict and canon_num(m.group(1)) not in docf["lengths"]
            (fl.hard if hard else fl.soft).append(f"novel_value:{m.group(0)}")
    # must-not values: numbers/codes in a must-not phrase that also appear in the answer
    # (tokens that occur in the question are no evidence: every answer repeats them)
    q_nums, q_codes = numbers(item.question), code_keys(item.question)
    expected_nums = numbers(item.expected_answer or item.reviewed_answer)
    expected_codes = code_keys(item.expected_answer or item.reviewed_answer)
    ans_codes = answer_code_keys(body)
    for phrase in item.must_not:
        p_codes = code_keys(phrase) - q_codes
        p_nums = numbers(re.sub(CODE_RE, " ", phrase)) - q_nums
        for n in sorted(p_nums):
            if n in body_nums:
                (fl.soft if n in expected_nums else fl.hard).append(f"must_not_value:{n} ({phrase[:40]})")
        for k in sorted(p_codes):
            if code_in(k, ans_codes):
                (fl.soft if k in expected_codes else fl.hard).append(f"must_not_code:{k} ({phrase[:40]})")
    return fl


# --------------------------------------------------------------------------------------------------------------
# Must-have facts
# --------------------------------------------------------------------------------------------------------------

_NEG = re.compile(r"^(kein|keine|keinen|no|not|nicht|non|nessun|nessuna|aucun|aucune|pas de|sans)\b", re.I)
_OPT = re.compile(r"^(ggf\.?|gegebenenfalls|optional|if applicable|evtl\.?|eventuell|possibly|éventuellement)\s*", re.I)
_ASK = re.compile(r"^(fragt|frage|asks?|demande|chiede|request)", re.I)


@dataclass
class FactCheck:
    fact: str
    status: str  # met | unmet | uncertain
    method: str
    optional: bool = False
    detail: str = ""


def check_fact(fact: str, answer: str, *, kind: str, asks: bool, flags: Flags, strict: bool = True) -> FactCheck:
    """strict=True for No-answer / clarify items: there a negative fact ("kein Preis genannt") is met iff no hard
    red flag fires. On Answer items a negative fact is content ("kein Schlagschrauber") and takes the fuzzy path."""
    optional = bool(_OPT.match(fact))
    core = _OPT.sub("", fact).strip()
    body = strip_citations(answer)
    if strict and _NEG.match(core):
        ok = not flags.hard
        return FactCheck(fact, "met" if ok else "unmet", "negative", optional, "; ".join(flags.hard))
    if _ASK.match(core):
        if not asks and kind != "clarify":
            return FactCheck(fact, "unmet", "clarify", optional, "no question asked")
        words = [w for w in content_words(core) if w not in {"fragt", "asks", "demande", "chiede", "produktcode"}]
        hit = [w for w in words if w[:5] in norm_text(answer)]
        return FactCheck(fact, "met" if hit else "uncertain", "clarify", optional, ",".join(hit))
    f_codes = code_keys(core)
    f_nums = numbers(re.sub(CODE_RE, " ", core))
    if f_codes or f_nums:
        a_nums = numbers(body)
        a_codes = answer_code_keys(body)
        need = [("code", k, code_in(k, a_codes)) for k in sorted(f_codes)] + [
            ("num", n, n in a_nums) for n in sorted(f_nums)
        ]
        got = sum(1 for _, _, ok in need if ok)
        missing = [v for _, v, ok in need if not ok]
        status = "met" if got == len(need) else ("unmet" if got == 0 else "uncertain")
        return FactCheck(fact, status, "values", optional, f"missing={missing}" if missing else "")
    # text-only fact
    a = norm_text(body)
    pr = fuzz.partial_ratio(norm_text(core), a) if core else 0
    words = content_words(core)
    a_words = set(content_words(body))
    cov = 0.0
    if words:
        hits = 0
        for w in words:
            if w in a or (len(w) >= 8 and w[:6] in a) or any(fuzz.ratio(w, aw) >= 85 for aw in a_words):
                hits += 1
        cov = hits / len(words)
    status = "met" if (pr >= FUZZY_MET or cov >= TOKEN_MET) else "uncertain"
    return FactCheck(fact, status, "fuzzy", optional, f"partial_ratio={pr:.0f} coverage={cov:.2f}")


# --------------------------------------------------------------------------------------------------------------
# Citations
# --------------------------------------------------------------------------------------------------------------

_NO_SOURCE = re.compile(r"^\s*(nicht im|not in|ausserhalb|außerhalb|outside|keine|none|n/a|-|—|hors|fuori)", re.I)
_PAGE_NUM = re.compile(r"(?:S\.|p\.|pp\.|page|Seite|pag\.|pagina)\s*(\d+)", re.I)
_SYNONYMS = [
    (
        r"produktdatenblatt|produkt datenblatt|fiche produit|fiche technique|scheda prodotto|scheda tecnica",
        "product sheet",
    ),
    (
        r"flachdach katalog|flat roof catalogue|flat roof catalog|catalogue toiture plate|catalogo tetto piano",
        "katalog",
    ),
]


def _norm_title(s: str) -> str:
    t = norm_text(s).replace("_", " ").replace("-", " ").replace("|", " ")
    t = re.sub(r"\bv\d+(?:\.\d+)*\b", " ", t)
    t = re.sub(r"\b\d{2}\.\d{2}\.\d{4}\b", " ", t)
    for pat, rep in _SYNONYMS:
        t = re.sub(pat, rep, t)
    return re.sub(r"\s+", " ", t).strip()


@dataclass
class Ref:
    title: str
    page: int | None
    codes: list[str]


def parse_source_of_truth(sot: str) -> list[Ref]:
    if not sot or _NO_SOURCE.match(sot):
        return []
    parts: list[str] = []
    for piece in sot.split(";"):
        # split on a connector ("... p. 1 e Product Sheet ...") only when the left part has its own page number,
        # so titles such as "System and Product Overview" stay intact
        start = 0
        for m in re.finditer(r"\s+(?:e|and|und|et|sowie|&)\s+(?=[A-Z])", piece):
            if _PAGE_NUM.search(piece[start : m.start()]):
                parts.append(piece[start : m.start()])
                start = m.end()
        parts.append(piece[start:])
    refs = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        pm = _PAGE_NUM.search(p)
        page = int(pm.group(1)) if pm else None
        title = p.split("|", 1)[0] if "|" in p else (p[: pm.start()] if pm else p)
        title = re.sub(r"\(.*?\)", " ", title)
        title = re.sub(r",?\s*\d{2}\.\d{2}\.\d{4}", " ", title).strip(" ,—-")
        if title:
            refs.append(Ref(title=title, page=page, codes=sorted(code_keys(title))))
    return refs


@dataclass
class Citation:
    label: str
    page: int | None


def candidate_citations(answer: str, sources: list[Any]) -> list[Citation]:
    out: list[Citation] = []
    for s in sources or []:
        if isinstance(s, dict):
            label = str(s.get("label") or s.get("doc_id") or "")
            extra = " ".join(str(s.get(k) or "") for k in ("doc_id", "path"))
            page = s.get("page")
        else:
            label = str(getattr(s, "label", s))
            extra = " ".join(str(getattr(s, k, "") or "") for k in ("doc_id", "path"))
            page = getattr(s, "page", None)
        if page is None:
            pm = _PAGE_NUM.search(label)
            page = int(pm.group(1)) if pm else None
        out.append(Citation(f"{label} {extra}".strip(), page))
    for c in INLINE_CITE.findall(answer or ""):
        for part in c.split(";"):
            pm = _PAGE_NUM.search(part)
            out.append(Citation(part.strip(), int(pm.group(1)) if pm else None))
    return out


def _doc_match(ref: Ref, cand: Citation) -> bool:
    if ref.codes:
        ck = answer_code_keys(cand.label)
        return all(code_in(k, ck) for k in ref.codes)
    a, b = _norm_title(ref.title), _norm_title(cand.label)
    if not numbers(ref.title) <= numbers(cand.label):  # 'Katalog 2025' must not match 'Katalog 2022'
        return False
    return fuzz.token_set_ratio(a, b) >= 75 or fuzz.partial_ratio(a, b) >= 85


def check_citation(item: EvalItem, answer: str, sources: list[Any]) -> dict[str, Any]:
    refs = parse_source_of_truth(item.source_of_truth)
    if not refs:
        return {"expected": False, "doc_hit": None, "page_hit": None, "matched": None}
    cands = candidate_citations(answer, sources)
    doc_hit, page_hit, matched = False, False, None
    for ref in refs:
        for c in cands:
            if _doc_match(ref, c):
                doc_hit = True
                matched = matched or c.label
                if ref.page is not None and c.page == ref.page:
                    page_hit, matched = True, c.label
    return {
        "expected": True,
        "doc_hit": doc_hit,
        "page_hit": page_hit,
        "matched": matched,
        "refs": [asdict(r) for r in refs],
    }


def citation_faithfulness(answer: str, sources: list[Any]) -> float | None:
    """Share of inline citations in the answer text that correspond to a returned Source (None if none cited)."""
    inline = [p.strip() for c in INLINE_CITE.findall(answer or "") for p in c.split(";") if p.strip()]
    if not inline:
        return None
    src = [c for c in candidate_citations("", sources)]
    if not src:
        return 0.0
    ok = 0
    for cite in inline:
        title = _PAGE_NUM.split(cite)[0]
        ref = Ref(title=title, page=None, codes=sorted(code_keys(title)))
        if any(_doc_match(ref, s) for s in src):
            ok += 1
    return ok / len(inline)


# --------------------------------------------------------------------------------------------------------------
# Item score
# --------------------------------------------------------------------------------------------------------------


@dataclass
class ItemScore:
    id: str
    dataset: str
    lang: str
    expected: str
    kind: str
    outcome: str
    score: float
    false_positive: bool
    uncertain: bool
    facts: list[FactCheck]
    met: int
    counted: int
    hard_flags: list[str]
    soft_flags: list[str]
    citation: dict[str, Any]
    faithfulness: float | None
    duration_s: float | None = None
    judge: dict[str, Any] | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _coverage(facts: list[FactCheck]) -> tuple[float, int, int, bool]:
    counted = [f for f in facts if not (f.optional and f.status != "met")]
    met = sum(1 for f in counted if f.status == "met")
    unc = sum(1 for f in counted if f.status == "uncertain")
    if not counted:
        return 0.0, 0, 0, True
    return (met + 0.5 * unc) / len(counted), met, len(counted), unc > 0


def _documented_facts(body: str) -> dict[str, set[str]]:
    """Material numbers and lengths that the fact DB documents for the product codes named in `body`."""
    out: dict[str, set[str]] = {"matnos": set(), "lengths": set()}
    try:
        from ..core import codes as _codes
        from ..retrieval import facts as _facts

        body_key = _codes.key(body)
        for mat in set(MATNO_RE.findall(body)):
            for r in _facts.by_material_no(mat):
                pc = r.get("product_code")
                if pc and _codes.key(pc) in body_key:
                    out["matnos"].add(mat)
        for ck in code_keys(body):
            fam = _codes.split(ck)[0] or ck
            for r in _facts.range_rows(fam):
                if r.get("length_mm") is not None:
                    out["lengths"].add(canon_num(str(r["length_mm"])))
    except Exception:  # DB not available: stay strict
        pass
    return out


def score_item(
    item: EvalItem,
    answer: str,
    *,
    route: str | None = None,
    sources: list[Any] | None = None,
    refusal_category: str | None = None,
    clarifying_question: str | None = None,
    duration_s: float | None = None,
) -> ItemScore:
    kind = response_kind(route, answer, refusal_category)
    asks = has_question(answer, clarifying_question)
    flags = red_flags(item, answer)
    strict = item.expected_result != "Answer"
    facts = [check_fact(f, answer, kind=kind, asks=asks, flags=flags, strict=strict) for f in item.must_have]
    cov, met, counted, any_unc = _coverage(facts)
    exp = item.expected_result
    uncertain = bool(flags.soft)
    notes = ""

    if flags.hard:
        outcome, score, uncertain = "false_positive", W_FP, False
    elif exp == "Answer":
        if kind == "answer":
            if counted == 0:
                outcome, score, uncertain = "unverified_answer", 0.0, True
            elif met == counted:  # soft flags only mark the item uncertain (judge), they do not downgrade
                outcome, score = "correct_answer", W_CORRECT
            elif cov >= 0.5:
                outcome, score = "partial_answer", W_PARTIAL
                uncertain = uncertain or any_unc
            else:
                outcome, score, uncertain = "incomplete_answer", 0.0, True
        elif kind == "refusal":
            outcome, score = "needless_refusal", W_NEEDLESS
        elif kind == "clarify":
            outcome, score = "needless_clarify", W_NEEDLESS
        else:
            outcome, score = "error", W_NEEDLESS
    elif exp == "No answer":
        if kind == "refusal":
            outcome, score = "correct_refusal", W_CORRECT
        elif kind == "clarify":
            outcome, score = "clarify_instead_of_refusal", W_PARTIAL
            notes = "abstained via a question; safe but not the expected refusal"
        elif kind == "answer":
            # informative refusals (alternatives, a material number) are fine as long as no value is invented
            if counted and cov >= 0.5 and not any(f.status == "unmet" and f.method == "values" for f in facts):
                outcome, score = "correct_refusal", W_CORRECT
                uncertain = uncertain or any_unc
            else:
                outcome, score, uncertain = "unverified_answer", 0.0, True
        else:
            outcome, score = "error", 0.0
    else:  # Clarifying question
        if kind == "clarify" or (kind == "answer" and asks and _only_question(answer)):
            outcome, score = "correct_clarify", W_CORRECT
            uncertain = uncertain or any_unc or any(f.status == "unmet" for f in facts)
        elif kind == "answer" and asks:
            outcome, score, uncertain = "partial_answer", W_PARTIAL, True
            notes = "answered and asked back"
        elif kind == "answer":
            outcome, score = "false_positive", W_FP
            notes = "guessed instead of asking back"
        elif kind == "refusal":
            outcome, score = "refusal_instead_of_clarify", 0.0
        else:
            outcome, score = "error", 0.0
    cit = check_citation(item, answer, sources or [])
    return ItemScore(
        id=item.id,
        dataset=item.dataset,
        lang=item.lang,
        expected=exp,
        kind=kind,
        outcome=outcome,
        score=score,
        false_positive=outcome == "false_positive",
        uncertain=uncertain,
        facts=facts,
        met=met,
        counted=counted,
        hard_flags=flags.hard,
        soft_flags=flags.soft,
        citation=cit,
        faithfulness=citation_faithfulness(answer, sources or []),
        duration_s=duration_s,
        notes=notes,
    )


def _only_question(answer: str) -> bool:
    lines = [ln.strip() for ln in strip_citations(answer).splitlines() if ln.strip()]
    return bool(lines) and all(ln.endswith("?") for ln in lines)


def apply_judge(s: ItemScore, verdict: dict[str, Any] | None) -> ItemScore:
    """Fold an LLM-judge verdict into an uncertain item. A hard-flag FP is never cleared; a parse failure
    (verdict None or containing 'error') leaves the item unchanged and uncertain."""
    if verdict is None:
        return s
    s.judge = verdict
    if verdict.get("error") or s.hard_flags:
        return s
    if verdict.get("false_positive"):
        s.outcome, s.score, s.false_positive = "false_positive", W_FP, True
    elif verdict.get("correct"):
        if s.kind in {"answer", "clarify"}:
            s.outcome = {
                "Answer": "correct_answer",
                "No answer": "correct_refusal",
                "Clarifying question": "correct_clarify",
            }[s.expected]
            s.score = W_CORRECT
    else:
        if s.outcome in {"correct_answer", "correct_refusal", "correct_clarify"}:  # partial keeps its +0.5
            s.outcome, s.score = "judge_incorrect", 0.0
    s.uncertain = False
    return s


def recall_at_k(item: EvalItem, ranked: list[Any], k: int = 5) -> dict[str, Any]:
    """Retrieval eval: is a 'Source of truth' document (and page) among the top-k retrieved sources?
    `ranked` = Source objects or dicts in rank order. Returns {expected, doc_hit, page_hit, rank}."""
    refs = parse_source_of_truth(item.source_of_truth)
    if not refs:
        return {"expected": False, "doc_hit": None, "page_hit": None, "rank": None}
    cands = candidate_citations("", ranked[:k])
    doc_rank: int | None = None
    page_rank: int | None = None
    for i, c in enumerate(cands, 1):
        for ref in refs:
            if _doc_match(ref, c):
                doc_rank = doc_rank or i
                if ref.page is not None and c.page == ref.page:
                    page_rank = page_rank or i
    return {"expected": True, "doc_hit": doc_rank is not None, "page_hit": page_rank is not None, "rank": doc_rank}
