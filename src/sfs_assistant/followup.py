"""Chat follow-ups: turn a short reply into a complete question, visibly and deterministically.

The pipeline answers one question at a time (the batch run stays that way). In the chat a roofer answers the
assistant's follow-up question with "160 mm", or asks "und auf Beton?" after an answer about Holz. Both are
useless alone. Instead of giving the model a hidden chat history (old context is how a confident wrong answer is
made), this module rewrites the reply into one complete question, which the UI shows ("understood as: …"):

  * reply to a follow-up question     ->  previous question + ", " + reply
        "Welche Tülle passt zur TI-T25-6,3 auf Beton?" + "160 mm"
        -> "Welche Tülle passt zur TI-T25-6,3 auf Beton, 160 mm"
  * short follow-up naming a substrate ->  previous question with the substrate swapped
        "Kann ich die BS-6,1 auf Holz verwenden?" + "Und auf Beton?"
        -> "Kann ich die BS-6,1 auf Beton verwenden?"
  * short follow-up naming a thickness ->  previous question with the thickness swapped
  * anything else (own product code, long question, nothing to swap) -> the question as typed
"""

from __future__ import annotations

import re

from .core import codes
from .core.slots import SUBSTRATES

MAX_SHORT_WORDS = 6  # longer messages are new questions, not follow-ups
MAX_REPLY_WORDS = 8  # a reply to a follow-up question ("160 mm", "Holz, 22 mm Schalung")
# a build-up thickness: 2-3 digits, not the decimals of a sheet thickness ("0,88 mm")
_MM = re.compile(r"(?<![\d,.])(\d{2,3})\s*mm\b", re.I)


def _names_product(text: str) -> bool:
    """True if the text names a known SFS product (the pipeline's vocabulary; "bei 200" is not one)."""
    try:
        from .retrieval.facts import code_index

        return any(r.exists or r.family_known for r in code_index().resolve(text))
    except Exception:  # noqa: BLE001  no fact database: fall back to code-shaped tokens with a separator
        return any(re.search(r"[-,/]", c) for c in codes.candidates(text))


def _substrate_span(text: str) -> tuple[str, re.Match[str]] | None:
    """(substrate, match of the whole word containing a substrate term), first in the text."""
    best: tuple[str, re.Match[str]] | None = None
    for sub, words in SUBSTRATES.items():
        for w in words:
            if " " in w:
                continue
            m = re.search(rf"\w*{re.escape(w)}\w*", text, re.I)
            if m and (best is None or m.start() < best[1].start()):
                best = (sub, m)
    return best


def resolve(question: str, prev: str | None, asked_back: bool) -> tuple[str, str | None]:
    """(question to answer, how it was built: None | 'reply' | 'substrate' | 'thickness')."""
    q = question.strip()
    prev = (prev or "").strip()
    if not prev or not q:
        return q, None
    # a short reply to the assistant's follow-up question; a question of its own ("Gibt es die DT-14?") is not one
    if asked_back and len(q.split()) <= MAX_REPLY_WORDS and "?" not in q:
        return f"{prev.rstrip(' ?!.')}, {q.rstrip(' ?!.')}"[:600], "reply"
    if len(q.split()) > MAX_SHORT_WORDS or _names_product(q):
        return q, None  # names its own product, or is a question of its own
    new_sub, old_sub = _substrate_span(q), _substrate_span(prev)
    if new_sub and old_sub and new_sub[0] != old_sub[0]:
        m = old_sub[1]
        return prev[: m.start()] + new_sub[1].group(0) + prev[m.end() :], "substrate"
    new_mm, old_mm = _MM.search(q), ([*_MM.finditer(prev)] or [None])[-1]  # the last thickness is the build-up
    if new_mm and old_mm and new_mm.group(1) != old_mm.group(1):
        return prev[: old_mm.start(1)] + new_mm.group(1) + prev[old_mm.end(1) :], "thickness"
    return q, None
