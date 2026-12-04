"""Common output of the answer paths (template / rag / refusal) before verification and rendering."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.types import Claim, Confidence, EvidenceItem, RefusalCategory, Route, Source


@dataclass
class Draft:
    route: Route
    sentences: list[str] = field(default_factory=list)  # answer body, already in the user's language
    claims: list[Claim] = field(default_factory=list)  # verifiable claims (template/rag); refusals may have none
    evidence: list[EvidenceItem] = field(default_factory=list)
    clarifying_question: str | None = None
    confidence: Confidence = "Hoch"
    refusal_category: RefusalCategory | None = None
    notes: list[str] = field(default_factory=list)  # internal flags, e.g. 'incomplete'
    notes_rendered: list[str] = field(default_factory=list)  # user-facing notes (already cited)

    def sources(self) -> list[Source]:
        used = {eid for c in self.claims for eid in c.evidence_ids}
        out: list[Source] = []
        for e in self.evidence:
            if (not used or e.id in used) and all(s.label != e.source.label for s in out):
                out.append(e.source)
        return out
