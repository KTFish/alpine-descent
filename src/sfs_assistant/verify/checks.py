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

_NUM = re.compile(r"(?<![\w])(\d+(?:[.,]\d+)*)(?![\w])")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = s.replace("×", "x").replace(" ", " ").replace(" ", " ").replace(" ", " ")
    return re.sub(r"\s+", " ", s)


def numbers(text: str) -> set[str]:
    """Numbers normalised: thousands separators removed, decimal comma -> dot."""
    out = set()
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
    miss_codes = [
        c for c in code_keys(claim.text)
        if c not in ev_codes and c not in ev_norm and (codes.split(c)[0] or c) in fams
    ]
    return (not missing and not miss_codes), missing + miss_codes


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
        if deterministic_source:
            c.checks["p_support"] = 1.0
            c.verified = True
            kept.append(c)
        else:
            todo.append((c, ev))
    if todo and FLAGS.verify_8b_support:
        # judge = the model that did NOT write the claims (cross-model check); 1-token logprob, parallel swarm
        judge = SETTINGS.model_judge
        with cf.ThreadPoolExecutor(max_workers=min(12, len(todo))) as ex:
            ps = list(ex.map(lambda ce: support_p(ce[0], ce[1], model=judge), todo))
        for (c, _ev), p in zip(todo, ps, strict=True):
            c.checks["p_support"] = round(p, 3)
            if p == SUPPORT_FAILED:
                c.checks["support_error"] = True
            if p < TAU_DROP:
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
