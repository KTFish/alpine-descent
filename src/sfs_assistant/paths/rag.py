"""(b) RAG path: Apertus-70B writes *structured claims* grounded in a labelled evidence pack.

The model never writes free prose directly to the user: it returns claims with evidence ids and verbatim
quotes; verification drops anything unsupported, and rendering adds citations deterministically.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from .. import llm
from ..config import FLAGS, SETTINGS
from ..core.types import Claim, EvidenceItem, Lang, Slots
from .base import Draft

log = logging.getLogger(__name__)

LANG_NAME = {"de": "German", "en": "English", "fr": "French", "it": "Italian"}

SYSTEM = """You are the SFS flat-roof fastening assistant for construction workers and technical staff.
You answer ONLY from the numbered evidence items provided. You have no other knowledge.

Rules:
1. Every factual statement must be supported by one or more evidence items. Cite them by id (e.g. "E2", "P3").
2. Copy numbers, units, product codes and article/material numbers EXACTLY as they appear in the evidence.
3. Never estimate, extrapolate, interpolate or derive values (not from neighbouring sizes, thicknesses or similar
   products). Never invent product codes, article numbers, document names or links.
4. If the evidence does not answer the question, set "answerable" to "no" and give no claims about it.
5. If the question pairs a product with a use the evidence does not document (e.g. a substrate not listed for that
   product), say what IS documented for that product and, if the evidence lists them, which products ARE documented
   for the asked use. Do not provide values for the undocumented combination.
6. If a key input is missing (exact product code, substrate, build-up thickness / clamping length CL, system),
   still give the documented part and add ONE short clarifying question.
7. Newer documents override older ones. Ignore evidence marked "superseded" when newer evidence covers the topic.
8. Prices, stock, EAN codes and wind-load design calculations are never in the evidence: do not answer them.
9. Keep every condition, restriction and the exact strength of statements as in the evidence: "required/must"
   stays required, "recommended" stays recommended, "if installed correctly" stays in the claim. Never turn a
   conditional statement into an unconditional one.
10. Write claims in {lang}, concise and technical, like an SFS application engineer. One fact per claim.
11. For each claim give "quote": a short verbatim excerpt (max 100 characters) copied from the cited evidence
    that supports it. At most 6 claims. Keep the JSON compact.

Return ONLY a JSON object:
{{"answerable": "yes" | "partial" | "no",
  "claims": [{{"text": "...", "evidence": ["E1"], "quote": "...", "core": true}}],
  "clarifying_question": null | "...",
  "list_may_be_incomplete": false}}"""


def _pack(evidence: list[EvidenceItem], max_chars: int = 2600) -> str:
    parts = []
    for e in evidence:
        txt = e.text if len(e.text) <= max_chars else e.text[:max_chars] + " …"
        sup = f" [{e.superseded_note}]" if e.superseded_note else ""
        date = f" | date {e.source.doc_date}" if e.source.doc_date else ""
        parts.append(f"### {e.id} | {e.source.label}{date}{sup}\n{txt}")
    return "\n\n".join(parts)


def _parse(text: str) -> dict[str, Any] | None:
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        # tolerate trailing commas
        try:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)))
        except json.JSONDecodeError:
            return None


def generate(question: str, lang: Lang, slots: Slots, evidence: list[EvidenceItem], hints: list[str]) -> tuple[Draft, dict[str, Any]]:
    user = (
        f"Question ({LANG_NAME[lang]}): {question}\n"
        + (f"Detected: {json.dumps({k: v for k, v in slots.__dict__.items() if v}, ensure_ascii=False)}\n" if slots else "")
        + ("Notes: " + " | ".join(hints) + "\n" if hints else "")
        + "\nEvidence:\n"
        + _pack(evidence)
    )
    messages = [{"role": "system", "content": SYSTEM.format(lang=LANG_NAME[lang])}, {"role": "user", "content": user}]
    info: dict[str, Any] = {}
    if FLAGS.thinking_pass:
        try:
            th = llm.chat(
                [{"role": "system", "content": "Analyse the evidence for the question. Which items answer it, which numbers are exact, what is missing or contradictory (newest wins)? Be brief."},
                 {"role": "user", "content": user}],
                model=SETTINGS.model_large + "-thinking", max_tokens=900, temperature=0,
            )
            analysis = re.sub(r"<\|inner_prefix\|>.*?<\|inner_suffix\|>", "", th.text, flags=re.S).strip() or th.text[-1500:]
            messages.append({"role": "assistant", "content": "Analysis notes: " + analysis[:2000]})
            messages.append({"role": "user", "content": "Now return the JSON."})
            info["thinking_ms"] = th.ms
        except Exception as exc:
            info["thinking_error"] = str(exc)
    res = llm.chat(messages, model=SETTINGS.model_writer, max_tokens=600, temperature=0)
    info["gen_ms"] = res.ms
    info["writer"] = SETTINGS.model_writer
    info["gen_tokens"] = res.completion_tokens
    data = _parse(res.text)
    d = Draft(route="rag", evidence=evidence)
    if data is None:
        info["parse_error"] = res.text[:300]
        d.confidence = "Niedrig"
        return d, info
    ids = {e.id for e in evidence}
    for c in data.get("claims") or []:
        if not isinstance(c, dict) or not c.get("text"):
            continue
        ev = [x for x in (c.get("evidence") or []) if x in ids]
        d.claims.append(Claim(text=str(c["text"]).strip(), evidence_ids=ev, quote=str(c.get("quote") or ""), core=bool(c.get("core", True))))
    cq = data.get("clarifying_question")
    d.clarifying_question = str(cq).strip() if cq else None
    info["answerable"] = data.get("answerable")
    if data.get("list_may_be_incomplete"):
        d.notes.append("incomplete")
    return d, info


REWRITE_SYSTEM = (
    "Translate the user's question into English. Keep product codes, numbers and units exactly as written. "
    "Do not add, explain or expand anything. Output only the translated question."
)


def rewrite_en(question: str) -> str | None:
    try:
        r = llm.chat(
            [{"role": "system", "content": REWRITE_SYSTEM}, {"role": "user", "content": question}],
            model=SETTINGS.model_small, max_tokens=60, temperature=0, timeout=SETTINGS.timeout_gate, retries=0,
        )
        return r.text.strip().splitlines()[0][:300] if r.text.strip() else None
    except Exception as exc:
        log.warning("rewrite failed: %s", exc)
        return None
