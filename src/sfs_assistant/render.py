"""Render a verified Draft into the SFS expert answer format:

<answer with inline citations>
<optional clarifying question>
KI Konfidenz: Hoch | Mittel | Niedrig
"""

from __future__ import annotations

from .core.types import Claim, EvidenceItem, Lang
from .i18n import conf_line, t
from .paths.base import Draft


def _labels(c: Claim, evidence: list[EvidenceItem]) -> str:
    m = {e.id: e for e in evidence}
    labels: list[str] = []
    for i in c.evidence_ids:
        if i in m and m[i].source.label not in labels:
            labels.append(m[i].source.label)
    return "; ".join(labels)


def rag_sentences(claims: list[Claim], evidence: list[EvidenceItem]) -> list[str]:
    """Group consecutive claims with the same citation into one sentence block."""
    out: list[str] = []
    buf: list[str] = []
    cur = None
    for c in claims:
        lab = _labels(c, evidence)
        if cur is not None and lab != cur:
            out.append(" ".join(buf) + f" ({cur}).")
            buf = []
        cur = lab
        buf.append(c.text.rstrip(". "))
        buf[-1] += "."
    if buf:
        out.append(" ".join(buf)[:-1] + f" ({cur}).")
    return out


def render(d: Draft, lang: Lang, *, dropped_any: bool = False) -> str:
    lines: list[str] = []
    if d.route == "rag":
        body = rag_sentences(d.claims, d.evidence)
        if dropped_any and body:
            body.append(t("partial_unknown", lang))
        lines += body
    else:
        lines += d.sentences
    lines += d.notes_rendered
    if d.clarifying_question:
        lines.append(d.clarifying_question)
    lines.append(conf_line(lang, d.confidence))
    return "\n".join(x for x in lines if x)
