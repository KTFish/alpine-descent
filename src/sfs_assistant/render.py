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
    return "; ".join(_prune(c, labels))


def _prune(c: Claim, labels: list[str]) -> list[str]:
    """If the claim cites the product sheet of a product it names, drop the product sheets of other products.

    "Le TS-6,0 convient pour le bois" cited the TS-6,0 sheet plus the FI-R-20, RP75n, RP50n and TPA50n sheets (their
    "products to combine with" tables mention TS-6,0). Those are true but noise; catalogues and FR Infos stay.
    """
    from .core import codes
    from .verify.checks import code_keys

    named = code_keys(c.text)
    if not named:
        return labels
    sheet = [lab for lab in labels if lab.startswith("Product Sheet")]
    own = [lab for lab in sheet if any(n.startswith(codes.split(codes.key(lab.split(",")[0][14:]))[0] or "~") or
                                       codes.key(lab.split(",")[0][14:]) in n for n in named)]
    if not own:
        return labels
    return [lab for lab in labels if not lab.startswith("Product Sheet") or lab in own]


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
