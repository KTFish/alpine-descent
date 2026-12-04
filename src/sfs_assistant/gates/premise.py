"""G2: premise check against the fact tables.

Claims "does not exist" only when (a) the product family's table parsed and passed all validators and
(b) the canonical code appears on no indexed page. Otherwise it reports "not found" (lower confidence).
Also surfaces supersession notes (renamed / pruned / replaced products).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core import codes
from ..retrieval import facts


@dataclass
class PremiseIssue:
    surface: str
    code_key: str
    family_key: str | None
    length: int | None
    kind: str  # 'nonexistent' | 'not_found'
    family_rows: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PremiseResult:
    resolved: list[codes.Resolved]
    issues: list[PremiseIssue]
    supersessions: list[dict[str, Any]]

    @property
    def has_nonexistent(self) -> bool:
        return any(i.kind == "nonexistent" for i in self.issues)


def check(question: str) -> PremiseResult:
    ci = facts.code_index()
    resolved = ci.resolve(question)
    issues: list[PremiseIssue] = []
    sups: list[dict[str, Any]] = []
    for r in resolved:
        sups += facts.supersession_for(r.key)
        if r.family and r.family != r.key:
            sups += facts.supersession_for(r.family)
        if r.exists or r.length is None or not r.family_known or r.family is None:
            continue
        fam_rows = facts.range_rows(r.family)
        if not fam_rows:
            continue
        if facts.family_validated(r.family) and not facts.code_on_any_page(r.key):
            issues.append(PremiseIssue(r.surface, r.key, r.family, r.length, "nonexistent", fam_rows))
        else:
            issues.append(PremiseIssue(r.surface, r.key, r.family, r.length, "not_found", fam_rows))
    # dedupe supersession rows
    seen: set[Any] = set()
    uniq = []
    for s in sups:
        if s["id"] not in seen:
            seen.add(s["id"])
            uniq.append(s)
    return PremiseResult(resolved, issues, uniq)
