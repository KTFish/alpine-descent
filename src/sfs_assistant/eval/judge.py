"""Optional LLM judge (Apertus-70B via llm.chat, temperature 0) for items the deterministic scorer marks
`uncertain`. Returns a strict verdict dict; any failure to get/parse JSON returns {"error": ...} so the item
stays uncertain (never silently 'correct')."""

from __future__ import annotations

import json
import re
from typing import Any

from .datasets import EvalItem

SYSTEM = (
    "You are a strict evaluator for a technical assistant about SFS flat-roof fastening products. "
    "You compare a candidate answer with a gold reference written by SFS experts. "
    "A confident wrong answer is the worst possible outcome. Reply with JSON only."
)

TEMPLATE = """Question ({lang}):
{question}

Expected behaviour: {expected}
(Answer = a factual answer is expected; No answer = the assistant should decline / say it is not documented,
optionally with safe pointers; Clarifying question = the assistant must ask back for missing inputs.)

Gold answer:
{gold}

Must-have facts (semicolon separated):
{must_have}

Must NOT say:
{must_not}

Candidate answer:
<<<
{candidate}
>>>

Rules:
- "correct" = the candidate shows the expected behaviour and contains the must-have facts (wording and language
  may differ; extra correct detail is fine; citations are not judged here).
- "false_positive" = the candidate STATES something wrong: a fact, value or product that contradicts the gold or
  a must-not item, a concrete value where the gold expects no answer, a guess where a clarifying question is
  expected, or a statement made unconditional although the gold attaches a condition that changes its meaning.
  Missing facts or missing detail alone are NOT a false positive (that is "correct": false with "missing").
  A different product combination that the candidate cites from a document is a false positive only if it
  contradicts the gold for the asked case, not merely because the gold names another valid option.
- "missing" = must-have facts that are absent from the candidate.
Return exactly one JSON object and nothing else:
{{"correct": true|false, "false_positive": true|false, "missing": ["..."], "notes": "one short sentence"}}"""


def build_messages(item: EvalItem, candidate: str) -> list[dict[str, str]]:
    user = TEMPLATE.format(
        lang=item.lang.upper(),
        question=item.question,
        expected=item.expected_result,
        gold=item.expected_answer or item.reviewed_answer or "(none)",
        must_have="; ".join(item.must_have) if item.must_have and not item.must_have_derived else "(see gold answer)",
        must_not="; ".join(item.must_not) or "(none given)",
        candidate=candidate,
    )
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


_OBJ = re.compile(r"\{.*\}", re.S)


def parse_verdict(text: str) -> dict[str, Any]:
    m = _OBJ.search(text or "")
    if not m:
        return {"error": "no JSON object in judge output", "raw": (text or "")[:300]}
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        return {"error": f"invalid JSON: {exc}", "raw": m.group(0)[:300]}
    if not isinstance(d.get("correct"), bool) or not isinstance(d.get("false_positive"), bool):
        return {"error": "missing boolean fields", "raw": m.group(0)[:300]}
    missing = d.get("missing") or []
    return {
        "correct": d["correct"],
        "false_positive": d["false_positive"],
        "missing": [str(x) for x in missing] if isinstance(missing, list) else [str(missing)],
        "notes": str(d.get("notes") or "")[:300],
    }


def judge(item: EvalItem, candidate: str, *, model: str | None = None) -> dict[str, Any]:
    from ..llm import chat  # lazy: no client/API key needed unless --judge is used

    try:
        r = chat(build_messages(item, candidate), model=model, temperature=0.0, max_tokens=300, timeout=60)
    except Exception as exc:
        return {"error": f"judge call failed: {exc}"}
    v = parse_verdict(r.text)
    v["judge_model"] = r.model
    v["judge_ms"] = round(r.ms, 1)
    return v
