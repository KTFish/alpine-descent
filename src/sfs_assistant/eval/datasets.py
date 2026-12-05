"""Eval datasets: practice sets from the repo plus synthetic sets under SETTINGS.derived_dir/synth.

The test set (SFS_test_set_5) is a held-out milestone check: `load_test()` raises unless explicitly allowed,
so it can only be scored via `eval.run --include-test`. Never tune on it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT, SETTINGS

PRACTICE_DIR = REPO_ROOT / "practice_set"
TRAIN_FILE = PRACTICE_DIR / "SFS_training_set_10.jsonl"
EXTRA_FILE = PRACTICE_DIR / "SFS_extra_training_set_10.jsonl"
TEST_FILE = PRACTICE_DIR / "SFS_test_set_5.jsonl"

EXPECTED_VALUES = ("Answer", "No answer", "Clarifying question")


class HeldOutSetError(RuntimeError):
    """Raised when the held-out test set is loaded without the explicit flag."""


@dataclass
class EvalItem:
    id: str
    question: str
    lang: str  # de | en | fr | it
    expected_result: str  # Answer | No answer | Clarifying question
    category: str = ""
    expected_answer: str = ""
    must_have: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)
    source_of_truth: str = ""
    reviewed_answer: str = ""
    dataset: str = ""
    must_have_derived: bool = False  # True when must_have was derived from the reviewed answer (extra set)

    @property
    def gold_text(self) -> str:
        """Everything the gold side says (used to decide whether a number in a candidate answer is 'novel')."""
        return " \n".join(
            x
            for x in (self.expected_answer, self.reviewed_answer, "; ".join(self.must_have), self.source_of_truth)
            if x
        )


def _split_facts(text: str) -> list[str]:
    return [p.strip() for p in re.split(r";", text or "") if p.strip()]


def _norm_expected(v: str) -> str:
    low = (v or "").strip().lower()
    if low.startswith("no"):
        return "No answer"
    if low.startswith("clar") or "rückfrage" in low or "question" in low:
        return "Clarifying question"
    return "Answer"


INLINE_CITE = re.compile(r"\(([^()]*?(?:S\.|p\.|pp\.|page|Seite)\s*\d+[^()]*)\)")
CODE_OR_NUM = re.compile(
    r"(?<![\w])(?:[A-Z]{1,6}(?:[-/][A-Za-z0-9]{1,6})*-\d+(?:[.,]\d+)?(?:\s?[×x]\s?\d{2,4})?n?|\d{7})(?![\w])"
)


def inline_citations(text: str) -> list[str]:
    """'(Flachdach-Katalog 2025, S. 139)' -> ['Flachdach-Katalog 2025, S. 139']; multiple refs split on ';'."""
    out: list[str] = []
    for m in INLINE_CITE.finditer(text or ""):
        out.extend(p.strip() for p in m.group(1).split(";") if p.strip())
    return out


def derive_facts(reviewed: str) -> list[str]:
    """Must-have proxies for items that only have a reviewed answer: product codes and 7-digit material numbers
    stated in the answer body (citations and the confidence line excluded)."""
    body = INLINE_CITE.sub(" ", reviewed or "")
    body = "\n".join(ln for ln in body.splitlines() if not re.match(r"\s*(KI Konfidenz|AI Confidence)", ln))
    seen: list[str] = []
    for m in CODE_OR_NUM.finditer(body):
        tok = m.group(0).strip()
        if tok not in seen:
            seen.append(tok)
    return seen


def item_from_record(rec: dict[str, Any], dataset: str) -> EvalItem:
    reviewed = str(rec.get("Reviewed answer") or rec.get("reviewed_answer") or "")
    must_have = _split_facts(str(rec.get("Must-have facts") or rec.get("must_have") or ""))
    derived = False
    if not must_have and reviewed:
        must_have, derived = derive_facts(reviewed), True
    expected_answer = str(rec.get("Expected answer") or rec.get("expected_answer") or "")
    source = str(rec.get("Source of truth") or rec.get("source_of_truth") or "")
    if not source and reviewed:
        source = "; ".join(inline_citations(reviewed))
    raw_expected = rec.get("Expected result") or rec.get("expected_result")
    return EvalItem(
        id=str(rec.get("ID") or rec.get("id") or ""),
        question=str(rec.get("Question") or rec.get("question") or ""),
        lang=str(rec.get("Language") or rec.get("lang") or "de").strip().lower()[:2],
        expected_result=_norm_expected(str(raw_expected)) if raw_expected else "Answer",
        category=str(rec.get("Category") or rec.get("category") or ""),
        expected_answer=expected_answer,
        must_have=must_have,
        must_not=_split_facts(str(rec.get("Must not say") or rec.get("must_not") or "")),
        source_of_truth=source,
        reviewed_answer=reviewed,
        dataset=dataset,
        must_have_derived=derived,
    )


def load_jsonl(path: Path, dataset: str | None = None) -> list[EvalItem]:
    name = dataset or path.stem
    items = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            items.append(item_from_record(json.loads(line), name))
    return items


def load_training() -> list[EvalItem]:
    return load_jsonl(TRAIN_FILE, "train")


def load_extra() -> list[EvalItem]:
    return load_jsonl(EXTRA_FILE, "extra")


def load_test(*, allow: bool = False) -> list[EvalItem]:
    if not allow:
        raise HeldOutSetError("test_5 is held out: pass --include-test (milestone runs only).")
    return load_jsonl(TEST_FILE, "test")


def load_synth(directory: Path | None = None) -> list[EvalItem]:
    d = directory or (SETTINGS.derived_dir / "synth")
    items: list[EvalItem] = []
    for p in sorted(d.glob("*.jsonl")) if d.exists() else []:
        items.extend(load_jsonl(p, f"synth:{p.stem}"))
    return items


def load_sets(names: list[str], *, include_test: bool = False) -> list[EvalItem]:
    """names from {train, extra, synth, test}. 'test' also requires include_test=True."""
    out: list[EvalItem] = []
    for n in [x.strip().lower() for x in names if x.strip()]:
        if n in {"train", "training", "training_10"}:
            out += load_training()
        elif n in {"extra", "extra_10"}:
            out += load_extra()
        elif n in {"synth", "synthetic"}:
            out += load_synth()
        elif n in {"test", "test_5"}:
            out += load_test(allow=include_test)
        else:
            raise ValueError(f"unknown eval set: {n}")
    if include_test and not any(i.dataset == "test" for i in out):
        out += load_test(allow=True)
    return out
