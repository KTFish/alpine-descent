"""Shared data contracts between pipeline stages. Keep these stable: every module depends on them."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Lang = Literal["de", "en", "fr", "it"]
Confidence = Literal["Hoch", "Mittel", "Niedrig"]
Route = Literal["template", "rag", "refuse", "clarify"]
RefusalCategory = Literal["commercial", "wind_load_design", "third_party_product", "off_topic", "not_documented", "meta"]


@dataclass
class Source:
    """A citable location. `label` is what the user sees, e.g. 'Product Sheet BS-6,1, V3.01, p. 2'."""

    doc_id: str
    label: str
    page: int | None = None  # printed page number used in the citation
    page_pdf: int | None = None  # 1-based PDF page (for opening the file)
    path: str | None = None  # path relative to SFS_DATA_DIR
    doc_date: str | None = None  # ISO date
    version: str | None = None

    def cite(self) -> str:
        return self.label


@dataclass
class EvidenceItem:
    """One unit of evidence handed to generation/verification: a page snippet or a table row."""

    id: str  # short handle used in prompts, e.g. "E3"
    kind: Literal["page", "row"]
    source: Source
    text: str  # page text (with contextual header) or a row rendered as a sentence
    table: str | None = None
    row: dict[str, Any] | None = None
    score: float = 0.0
    superseded_note: str | None = None


@dataclass
class Claim:
    text: str
    evidence_ids: list[str] = field(default_factory=list)
    quote: str = ""
    core: bool = True  # if a core claim fails verification, the answer degrades to "not certain"
    checks: dict[str, Any] = field(default_factory=dict)  # name -> pass/fail/score
    verified: bool | None = None


@dataclass
class Slots:
    products: list[str] = field(default_factory=list)  # canonical codes found in the question
    families: list[str] = field(default_factory=list)  # canonical family keys (without length)
    lengths: list[int] = field(default_factory=list)
    mat_nos: list[str] = field(default_factory=list)
    substrate: str | None = None  # steel | concrete | timber | aerated | hardboard | ...
    system: str | None = None  # isofast | isotak | isoweld
    build_up_mm: int | None = None  # CL / clamping length
    membrane: str | None = None
    board: str | None = None


@dataclass
class StageTrace:
    stage: str
    ms: float
    info: dict[str, Any] = field(default_factory=dict)


@dataclass
class Result:
    question: str
    lang: Lang
    route: Route
    answer: str  # final rendered text incl. citations, clarifying question and confidence line
    confidence: Confidence
    sources: list[Source] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)
    clarifying_question: str | None = None
    refusal_category: RefusalCategory | None = None
    trace: list[StageTrace] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""
    duration_s: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def sources_str(self) -> str:
        seen: list[str] = []
        for s in self.sources:
            if s.label not in seen:
                seen.append(s.label)
        return "; ".join(seen)
