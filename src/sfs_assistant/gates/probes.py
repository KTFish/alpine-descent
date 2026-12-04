"""G3 v2: Apertus-70B multiple-choice router + question-type classifier, one-token answers read from logprobs.

Measured on 4 Dec (33 labelled practice-style questions, never test_5):
- 8B yes/no probes ("is this commercial?") answered "no" almost always: chance level on the positives,
  regardless of prompt format. Rejected.
- 8B multiple choice: 27/33 zero-shot, 28/33 few-shot.
- 70B multiple choice zero-shot: 32/33 at p50 0.17 s (1 output token = prefill only, as fast as 8B).

Design:
- ROUTER: one multiple-choice question over 5 categories. Run twice in parallel with the letter order reversed
  (permutation ensemble against position bias); the probabilities are averaged.
- QTYPE: one multiple-choice question over 7 question types, in parallel.
- The LLM decides only WHAT KIND of question it is. Facts (product exists, codes, numbers) stay with the
  deterministic gates G1/G2/G4. A refusal from G3 needs p >= TAU_REFUSE and is overridden by a known product
  code for the off-topic case (see pipeline).
"""

from __future__ import annotations

import concurrent.futures as cf
import logging
import time
from dataclasses import dataclass, field

from .. import llm
from ..config import SETTINGS

log = logging.getLogger(__name__)
_POOL = cf.ThreadPoolExecutor(max_workers=12)

ROUTER_MODEL = SETTINGS.model_large

_SYS = (
    "You route questions for an assistant about SFS flat-roof fastening products (fasteners, sleeves, stress plates, "
    "setting tools). Questions may be German, English, French or Italian. Answer with exactly one letter."
)
CATEGORIES = [
    ("technical", "technical question about fastening products, substrates, installation, approvals or product data"),
    ("commercial", "commercial: price, cost, stock, delivery, ordering, EAN code, where to buy"),
    ("calculation", "building-specific calculation: wind load, fasteners per m², spacing, layout"),
    ("third_party", "asks whether SFS supplies non-SFS products (insulation, membranes, decks) or another maker's data"),
    ("off_topic", "unrelated to roofing"),
]
REFUSAL_OF = {"commercial": "commercial", "calculation": "wind_load_design", "third_party": "third_party_product", "off_topic": "off_topic"}

QTYPES = [
    ("matno_lookup", "look up an article/material number or a product designation"),
    ("range_lookup", "available lengths, sizes, packaging units or the material number of a given size"),
    ("selection", "select which sleeve/fastener/length/plate to use for a substrate and build-up thickness"),
    ("compatibility", "does product X fit/work with product Y or on substrate Z"),
    ("values", "load values: pull-out, pull-through, design or resistance values"),
    ("installation", "installation: tools, rpm, pre-drilling, setting, handling on site"),
    ("general", "general: description, differences between systems, anything else"),
]
LETTERS = "ABCDEFG"


@dataclass
class ProbeResult:
    category_probs: dict[str, float] = field(default_factory=dict)
    qtype_probs: dict[str, float] = field(default_factory=dict)
    ms: float = 0.0
    errors: list[str] = field(default_factory=list)

    @staticmethod
    def _top(d: dict[str, float], default: str) -> tuple[str, float]:
        if not d:
            return default, 0.0
        k = max(d, key=d.__getitem__)
        return k, d[k]

    @property
    def category(self) -> tuple[str, float]:
        return self._top(self.category_probs, "technical")

    @property
    def qtype(self) -> tuple[str, float]:
        return self._top(self.qtype_probs, "general")


def _mc(question: str, items: list[tuple[str, str]], reverse: bool, model: str) -> dict[str, float]:
    order = list(reversed(items)) if reverse else list(items)
    letters = LETTERS[: len(order)]
    opts = "\n".join(f"{letters[i]} = {desc}" for i, (_, desc) in enumerate(order))
    r = llm.ab_gate(_SYS, f"Question: {question}\n\n{opts}\nLetter:", options=tuple(letters), model=model)
    return {order[i][0]: r.probs.get(letters[i], 0.0) for i in range(len(order))}


def run(question: str, *, model: str | None = None) -> ProbeResult:
    model = model or ROUTER_MODEL
    t0 = time.perf_counter()
    jobs = {
        "cat_fwd": _POOL.submit(_mc, question, CATEGORIES, False, model),
        "cat_rev": _POOL.submit(_mc, question, CATEGORIES, True, model),
        "qtype": _POOL.submit(_mc, question, QTYPES, False, model),
    }
    res = ProbeResult()
    cat: list[dict[str, float]] = []
    for name, f in jobs.items():
        try:
            out = f.result()
        except Exception as exc:  # absent probe -> deterministic gates decide
            res.errors.append(f"{name}: {exc}")
            log.warning("probe %s failed: %s", name, exc)
            continue
        if name == "qtype":
            res.qtype_probs = out
        else:
            cat.append(out)
    if cat:
        res.category_probs = {k: sum(c.get(k, 0.0) for c in cat) / len(cat) for k, _ in CATEGORIES}
    res.ms = (time.perf_counter() - t0) * 1000
    return res


# a probe alone must be very sure before it refuses (tuned on train+extra+synth, never on test_5)
TAU_REFUSE = 0.90


def refusal_category(pr: ProbeResult) -> tuple[str | None, float]:
    cat, p = pr.category
    if cat != "technical" and p >= TAU_REFUSE:
        return REFUSAL_OF[cat], p
    return None, p


# ---- adapters for eval/gate_eval.py
def gate_fn(question: str) -> tuple[str, float]:
    cat, p = refusal_category(run(question))
    return ("reject", p) if cat else ("handle", 1 - p if p else 1.0)


def gate_fn_8b(question: str) -> tuple[str, float]:
    cat, p = refusal_category(run(question, model=SETTINGS.model_small))
    return ("reject", p) if cat else ("handle", 1.0)


def gate_fn_with_rules(question: str) -> tuple[str, float]:
    """The pipeline configuration: deterministic G1 rules first, G3 when the rules are silent or say off-topic."""
    from . import rules

    hit = rules.check(question)
    if hit is not None and hit.category != "off_topic" and not hit.soft:
        return "reject", 1.0
    cat, p = refusal_category(run(question))
    if cat:
        return "reject", p
    return "handle", 1.0


def rules_gate_fn(question: str) -> tuple[str, float]:
    """Baseline: deterministic G1 rules alone."""
    from . import rules

    return ("reject", 1.0) if rules.check(question) is not None else ("handle", 1.0)
