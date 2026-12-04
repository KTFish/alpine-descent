"""Claim verification. Order: cheap deterministic checks first, then Apertus yes/no support checks (parallel).

(1) quote check: the quote fuzzy-matches the cited evidence text
(2) number/code whitelist: every number and product code in the claim occurs in the cited evidence
(3) support check on SETTINGS.model_judge (default the 70B): A/B "does the evidence support the claim?" -> p(support),
    one call per claim in parallel. A failed call fails closed: the claim is dropped.
(4) 70B downgrade check: runs only when the judge is not the 70B, so with the defaults it is a no-op
A claim failing (1)+(2) or with p(support) < tau_drop is dropped. Unsupported claims never reach the user.
"""

from __future__ import annotations

import concurrent.futures as cf
import logging
import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz

from .. import llm
from ..config import FLAGS, SETTINGS
from ..core import codes
from ..core.types import Claim, EvidenceItem

SUPPORT_FAILED = -1.0  # sentinel from support_p when the call fails; below every threshold
_log = logging.getLogger(__name__)
TAU_DROP = 0.35  # calibrated later on the synthetic set
TAU_HIGH = 0.85

# a unit glued to the number counts as a boundary: "300mm" in "welche tülle bei 300mm aufbau" was not a number,
# so the correct CL-300 answer failed the whitelist and became "not documented"
_NUM = re.compile(r"(?<![\w])(\d+(?:[.,]\d+)*)(?:(?![\w])|(?=(?:mm|cm|kg|kn|m2|m²|m|er)\b))")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = s.replace("×", "x").replace(" ", " ").replace(" ", " ").replace(" ", " ")
    return re.sub(r"\s+", " ", s)


def numbers(text: str) -> set[str]:
    """Numbers normalised: thousands separators removed, decimal comma -> dot."""
    out = set()
    # French thousands "1 000" (narrow / no-break space): one number, not "1" and "000" (loop round 21: every French
    # selection answer with a PU of 1 000 lost its claim and became a refusal)
    text = re.sub(r"(?<=\d)[   ](?=\d{3}\b)", "", text)
    for raw in _NUM.findall(_norm(text)):
        v = raw
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", v):  # 1.500 / 2,000 thousands
            v = re.sub(r"[.,]", "", v)
        v = v.replace(",", ".")
        out.add(v.rstrip("0").rstrip(".") if "." in v else v)
    return out


def code_keys(text: str) -> set[str]:
    return {codes.key(c) for c in codes.candidates(text) if re.search(r"[A-Za-z]{2}", c)}


def evidence_text(ids: list[str], evidence: list[EvidenceItem]) -> str:
    m = {e.id: e for e in evidence}
    return "\n".join(m[i].text for i in ids if i in m)


def quote_ok(claim: Claim, ev_text: str) -> float:
    if not claim.quote.strip():
        return 0.0
    return fuzz.partial_ratio(_norm(claim.quote), _norm(ev_text)) / 100.0


def _known_families() -> set[str]:
    try:
        from ..retrieval.facts import code_index

        return set(code_index().families)
    except Exception:
        return set()


def whitelist_ok(claim: Claim, ev_text: str, question: str) -> tuple[bool, list[str]]:
    fams = _known_families()
    # numbers inside a known product code ("4,8" in "DT-14-4,8") are checked as part of the whole code below, not as
    # loose numbers: the number parser reads "DT-14-4,8 gibt" and "DT-14-4,8×38" differently
    loose = claim.text
    for c in codes.candidates(claim.text):
        k = codes.key(c)
        if re.search(r"[A-Za-z]{2}", c) and (codes.split(k)[0] or k) in fams:
            loose = loose.replace(c, " ")
    ev_nums = numbers(ev_text) | numbers(question)
    missing = [n for n in numbers(loose) if n not in ev_nums]
    ev_codes = {codes.key(c) for c in codes.candidates(ev_text)} | code_keys(question)
    ev_norm = codes.key(ev_text)
    # a family name is covered by any of its lengths in the evidence: "the <sleeve family> is documented from <min> to <max> mm"
    # cites rows RP75×20n … RP75×330n; the literal "RP75n" is not in them (the correct premise answer was dropped)
    ev_fams = {codes.strip_n(codes.split(e)[0] or e) for e in ev_codes}
    miss_codes = [
        c for c in code_keys(claim.text)
        if c not in ev_codes and c not in ev_norm and (codes.split(c)[0] or c) in fams
        and not (codes.split(c)[1] is None and codes.strip_n(codes.split(c)[0] or c) in ev_fams)
    ]
    return (not missing and not miss_codes), missing + miss_codes


def confused_codes(claim: Claim, question: str) -> list[str]:
    """Product codes in the claim that are near-misses of a code the user asked about, but not the same product.

    C8 SY-040: asked "TIA-T25-6,3 with IRD-82x40", the claim said IRD-82x40 is compatible with TI-T25-6,3. The
    whitelist passes (TI-T25-6,3 is in the evidence), but it is a different product. A near-miss = similar key
    (TI/TIA, IR/IRD, DT/DT-S) that is neither the asked code nor a length variant of it. Only drops, never adds.
    """
    asked = code_keys(question)
    if not asked:
        return []
    fams = _known_families()
    in_claim = code_keys(claim.text)
    stainless_q = bool(_STAINLESS.search(question))
    out = []
    for c in in_claim:
        if c in asked or (codes.split(c)[0] or c) not in fams:
            continue
        for a in asked:
            if c.startswith(a) or a.startswith(c) or codes.split(c)[0] == codes.split(a)[0]:
                break  # same product or a length variant of it
        else:
            for a in asked:
                if len(a) < 4 or fuzz.ratio(c, a) < 85:
                    continue
                if any(x.startswith(a) or a.startswith(x) for x in in_claim):
                    continue  # the claim names the asked product too ("DT-4,8 ... also as DT-S-4,8")
                if stainless_q and "S" in c.replace(a, ""):
                    continue  # stainless variant asked for ("gibt es die DT-4,8 in Edelstahl?")
                out.append(c)
                break
    return out


_STAINLESS = re.compile(r"edelstahl|rostfrei|stainless|inox|acciaio inossidabile|\bA[24]\b", re.I)


_BARE = re.compile(r"\b[A-Z][A-Z0-9]{1,5}\b")


def asked_keys(question: str) -> set[str]:
    """Product keys the question asks about: full codes ("TIA-T25-6,3") and bare family names users type ("TIA",
    "IR2", "TPR") when a known family starts with them."""
    fams = _known_families()
    keys = {k for k in code_keys(question) if (codes.split(k)[0] or k) in fams}
    for tok in _BARE.findall(question):
        k = codes.key(tok)
        if len(k) >= 2 and re.search(r"[A-Z]", k) and any(f.startswith(k) for f in fams):
            keys.add(k)
    return keys


def subject_mismatch(claim: Claim, question: str, evidence: list[EvidenceItem]) -> list[str]:
    """Known product codes in the claim when none of them is the asked product and none of the claim's sources is
    about the asked product (C8-loop: "How deep must I drill for TIA in concrete?" answered with the TS-6,0 setting
    depth from the TS-6,0 sheet). A claim citing the asked product's own document is kept ("TPR-6,3 Setzgerät?" ->
    "set with IP50-B", from the TPR-6,3 sheet)."""
    asked = asked_keys(question)
    if not asked:
        return []
    fams = _known_families()
    named = [c for c in code_keys(claim.text) if (codes.split(c)[0] or c) in fams]
    labels = {e.id: codes.key(e.source.label) for e in evidence}
    if not named:
        # no code in the claim ("the minimum setting depth is 25 mm"): its subject is whatever it cites. If every
        # source is another product's sheet, the value belongs to that product, not the asked one.
        src = [e.source.label for e in evidence if e.id in claim.evidence_ids]
        if src and all(s.startswith("Product Sheet") for s in src) and not any(
            a in labels.get(i, "") for i in claim.evidence_ids for a in asked
        ):
            return [s.split(",")[0] for s in src]
        return []
    if any(c.startswith(a) or a.startswith(c) for c in named for a in asked):
        return []
    if any(a in labels.get(i, "") for i in claim.evidence_ids for a in asked):
        return []
    return named


def board_mismatch(claim: Claim, question: str, evidence: list[EvidenceItem]) -> list[str]:
    """Boards the claim's sources are about when the question names a different board (C9 SY-196: "Fermacell
    Powerpanel 15 mm … vorbohren?" was answered from the Knauf Aquapanel pre-drilling sheet)."""
    from ..core.slots import BOARDS

    ql = question.lower()
    asked = {b for b in BOARDS if b in ql}
    if not asked:
        return []
    cited = [e.source.label.lower() for e in evidence if e.id in claim.evidence_ids]
    about = {b for lab in cited for b in BOARDS if b in lab} | {b for b in BOARDS if b in claim.text.lower()}
    return sorted(about) if about and not (about & asked) else []


_CL_RANGE = re.compile(
    r"(?:\bCL\b|clamping (?:length|range)|klemml\w*|longueur de serrage|lunghezza di serraggio)\D{0,12}?"
    r"(\d{2,3})\s*(?:mm\s*)?(?:[–-]|to|bis|à|a)\s*(\d{2,3})"
    r"|/(\d{2,3})-(\d{2,3})\b",  # combination codes end in their CL range: .../145-180
    re.I,
)


def cl_mismatch(claim: Claim, build_up_mm: int | None) -> bool:
    """True if the claim offers clamping ranges and none of them contains the asked build-up (C8 SY-035: asked
    250 mm, offered combinations for CL 145-180 and 150-230)."""
    if build_up_mm is None:
        return False
    ranges = []
    for m in _CL_RANGE.finditer(claim.text):
        lo, hi = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        lo, hi = int(lo), int(hi)
        if lo < hi:
            ranges.append((lo, hi))
    return bool(ranges) and not any(lo <= build_up_mm <= hi for lo, hi in ranges)


# v2 (default): element-wise check. v1 missed a distorted paraphrase ("magnets" -> "magnetic heaters", p=0.99).
_SUPPORT_SYS_V2 = (
    "You are a strict fact checker for technical product documentation. Decide whether the statement is fully "
    "supported by the evidence. Check every element separately: product names and codes, numbers and units, the kind of "
    "object (what the product IS), its function and purpose, and every condition or restriction. If the statement "
    "describes any element with a word or meaning that the evidence does not state (e.g. calls a magnet a heater, "
    "adds a property, changes a condition, generalises a specific case), it is NOT supported. "
    "Answer with one letter: A = every element is supported, B = at least one element is not supported."
)
_SUPPORT_SYS_V1 = (
    "You check whether a statement is fully supported by the given evidence text. Every number, product code and "
    "condition in the statement must be stated or directly entailed by the evidence. Answer with one letter: "
    "A = fully supported, B = not supported or only partially supported."
)


def support_p(claim: Claim, ev_text: str, *, model: str | None = None) -> float:
    system = _SUPPORT_SYS_V1 if FLAGS.support_prompt_v1 else _SUPPORT_SYS_V2
    try:
        r = llm.ab_gate(
            system,
            f"Evidence:\n{ev_text[:5000]}\n\nStatement: {claim.text}\n\nA or B?",
            model=model or SETTINGS.model_small,
            timeout=SETTINGS.timeout_verify,
        )
        return r.p("A")
    except Exception as exc:
        # fail closed: an unchecked claim never reaches the user (it is dropped; the documented rest stays)
        _log.warning("support check failed, claim dropped: %s", exc)
        return SUPPORT_FAILED


_RELEVANCE_SYS = (
    "You check whether a statement answers a construction worker's question about SFS flat-roof fastening products. "
    "A = the statement gives information the question asks for: the asked property, value, product, tool, condition "
    "or yes/no fact, also if it answers only part of the question or answers it indirectly (e.g. 'only for concrete' "
    "to 'can I use it in timber?'). "
    "B = the statement is about something else: a different property (e.g. material when asked about UV resistance, "
    "article number when asked about pieces per box), a different distance, product or situation, or only general "
    "background. Answer with one letter: A or B."
)
TAU_RELEVANCE = 0.25  # drop only clearly off-question claims; the support check already guards the facts
RELEVANCE_CHECK = True


def relevance_p(claim: Claim, question: str, *, model: str | None = None) -> float:
    """P(the claim answers the question). Fails open (1.0): this filter only removes true-but-off-question facts
    ("Abstand zur Dachkante?" answered with the sleeve-tip distance to the deck; "UV-beständig?" with "made of PP")."""
    try:
        r = llm.ab_gate(
            _RELEVANCE_SYS,
            f"Question: {question}\n\nStatement: {claim.text}\n\nA or B?",
            model=model or SETTINGS.model_judge,
            timeout=SETTINGS.timeout_verify,
        )
        return r.p("A")
    except Exception as exc:
        _log.warning("relevance check failed, claim kept: %s", exc)
        return 1.0


@dataclass
class VerifyReport:
    kept: list[Claim]
    dropped: list[Claim]
    min_p: float


def verify(claims: list[Claim], evidence: list[EvidenceItem], question: str, *, deterministic_source: bool = False) -> VerifyReport:
    """deterministic_source=True for the template path (claims built from SQL rows): LLM checks skipped."""
    kept: list[Claim] = []
    dropped: list[Claim] = []
    todo: list[tuple[Claim, str]] = []
    from ..core import slots as _slots
    from ..core.types import Slots

    build_up = _slots.extract(question, Slots()).build_up_mm
    for c in claims:
        ev = evidence_text(c.evidence_ids, evidence)
        if not c.evidence_ids or not ev:
            c.checks["no_evidence"] = True
            c.verified = False
            dropped.append(c)
            continue
        q = quote_ok(c, ev)
        wl, miss = whitelist_ok(c, ev, question)
        c.checks.update({"quote": round(q, 2), "whitelist": wl, "missing": miss})
        if not wl or (q < 0.75 and not deterministic_source):
            c.verified = False
            dropped.append(c)
            continue
        if not deterministic_source:
            conf = confused_codes(c, question)
            other = [] if conf else (subject_mismatch(c, question, evidence) or board_mismatch(c, question, evidence))
            if conf or other or cl_mismatch(c, build_up):
                c.checks.update({"confused_codes": conf, "other_product": other, "cl_mismatch": not (conf or other)})
                c.verified = False
                dropped.append(c)
                continue
        if deterministic_source:
            c.checks["p_support"] = 1.0
            c.verified = True
            kept.append(c)
        else:
            todo.append((c, ev))
    if todo and FLAGS.verify_8b_support:
        # judge = the model that did NOT write the claims (cross-model check); 1-token logprob, parallel swarm
        judge = SETTINGS.model_judge

        with cf.ThreadPoolExecutor(max_workers=min(16, 2 * len(todo))) as ex:
            fs = [ex.submit(support_p, c, ev, model=judge) for c, ev in todo]
            fr = [ex.submit(relevance_p, c, question, model=judge) if RELEVANCE_CHECK else None for c, _ in todo]
            ps = [f.result() for f in fs]
            rs = [f.result() if f else 1.0 for f in fr]
        for (c, _ev), p, rel in zip(todo, ps, rs, strict=True):
            c.checks["p_support"] = round(p, 3)
            c.checks["p_relevant"] = round(rel, 3)
            if p == SUPPORT_FAILED:
                c.checks["support_error"] = True
            if rel < TAU_RELEVANCE:
                c.checks["off_question"] = True
            if p < TAU_DROP or rel < TAU_RELEVANCE:
                c.verified = False
                dropped.append(c)
            else:
                c.verified = True
                kept.append(c)
    else:
        for c, _ in todo:
            c.verified = True
            kept.append(c)
    if FLAGS.verify_70b_downgrade and SETTINGS.model_judge != SETTINGS.model_large and not deterministic_source and kept:
        low = [c for c in kept if c.checks.get("p_support", 1) < TAU_HIGH]
        with cf.ThreadPoolExecutor(max_workers=min(8, max(1, len(low)))) as ex:
            ps70 = list(ex.map(lambda c: support_p(c, evidence_text(c.evidence_ids, evidence), model=SETTINGS.model_large), low))
        for c, p in zip(low, ps70, strict=True):
            c.checks["p_support_70b"] = round(p, 3)
            if p < TAU_DROP:
                kept.remove(c)
                c.verified = False
                dropped.append(c)
    min_p = min((c.checks.get("p_support", 1.0) for c in kept), default=0.0)
    return VerifyReport(kept, dropped, min_p)


def post_render_ok(text: str, allowed_sources: str) -> tuple[bool, list[str]]:
    """Every number in the final answer must occur in the verified claims/evidence/question text."""
    allowed = numbers(allowed_sources)
    extra = [n for n in numbers(text) if n not in allowed]
    return (not extra), extra
