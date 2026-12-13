"""G3: LLM scope gates on Apertus-8B.

Two variants, compared by the eval (team decision: keep both until numbers decide):
- `filter_gate`: the team baseline `src/gate.py::classify_query` (tool-call, handle/reject, fail-open).
- `ab_scope_gate`: Kev-style single-token A/B decision read from logprobs -> p(in scope).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .. import llm

log = logging.getLogger(__name__)

_AB_SYSTEM = (
    "You are a strict intake classifier for an assistant that answers technical questions about SFS flat-roof "
    "fastening products, using only SFS technical documents (product sheets, catalogues, approvals, declarations of "
    "performance, warranties, technical memos). In scope: SFS fasteners, sleeves, stress plates, setting tools, their "
    "dimensions, material numbers, packaging units, substrates (steel deck, concrete, timber, aerated concrete, "
    "hardboard), membranes and insulation only in relation to fastening, installation, pre-drilling, approvals, "
    "warranties, product changes, looking up an article/material number or product designation. Out of scope: prices, stock, delivery, EAN codes, ordering, building-level wind-load "
    "design calculations, supplying non-SFS products, anything unrelated.\n"
    "Questions may be German, English, French or Italian. Decide only the TOPIC, not whether the answer is known. "
    "Any technical question about roofing fasteners, sleeves, plates, membranes, insulation fastening, substrates or "
    "SFS product codes is in scope, even if very specific. "
    "Answer with exactly one letter: A = in scope, B = out of scope."
)


@dataclass
class GateVerdict:
    name: str
    in_scope: bool
    p_in_scope: float
    ms: float
    detail: str = ""


def ab_scope_gate(question: str) -> GateVerdict:
    t0 = time.perf_counter()
    try:
        r = llm.ab_gate(_AB_SYSTEM, f"Question: {question}\nA or B?")
        return GateVerdict("ab_8b", r.p("A") >= 0.5, r.p("A"), r.ms, f"raw={r.raw[:3]}")
    except Exception as exc:  # fail-open: the deterministic gates still apply
        log.warning("ab gate failed: %s", exc)
        return GateVerdict("ab_8b", True, 0.5, (time.perf_counter() - t0) * 1000, f"error:{exc}")


def filter_gate(question: str) -> GateVerdict:
    t0 = time.perf_counter()
    try:
        from src.gate import classify_query  # team baseline (PR #3)

        r = classify_query(question, timeout=4.0)
        return GateVerdict(
            "filter_8b_toolcall",
            r.decision == "handle",
            1.0 if r.decision == "handle" else 0.0,
            r.latency_ms,
            f"{r.reason_category}{' fallback' if r.fallback_triggered else ''}",
        )
    except Exception as exc:
        log.warning("filter gate failed: %s", exc)
        return GateVerdict("filter_8b_toolcall", True, 0.5, (time.perf_counter() - t0) * 1000, f"error:{exc}")


# adapters for `python -m src.sfs_assistant.eval.gate_eval --gate ...`
def filter_gate_fn(question: str) -> tuple[str, float]:
    v = filter_gate(question)
    return ("handle" if v.in_scope else "reject"), v.p_in_scope


def ab_gate_fn(question: str) -> tuple[str, float]:
    v = ab_scope_gate(question)
    return ("handle" if v.in_scope else "reject"), v.p_in_scope
