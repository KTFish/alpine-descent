"""Newest document wins for article numbers: the DE/IT flat-roof catalogue (2025) lists older article numbers and
packaging units for 144 fastener rows than the product sheets V3.01 (2026), e.g. BS-4,8×70: catalogue 1746729 / PU 500,
product sheet 2143968 / PU 1000. The SFS expert answers use the product-sheet numbers (FS-003, FS-017).

Answers built from catalogue selection tables (or written from catalogue pages) quote the catalogue number. This step
runs after routing and before verification: every catalogue article number that the newer product sheet contradicts
is replaced by the sheet's material number (only where docs.doc_date says the sheet is newer) (and its PU when the old PU follows it), the sheet row is added as
evidence for that claim, and one note says where the numbers come from. Deterministic, SQL only.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from ..core.types import EvidenceItem, Lang
from ..retrieval import facts
from .base import Draft
from .template import _fmt_int

NOTE = {
    "de": "Materialnummern und VPE nach den neueren Produktdatenblättern ({src}); der Flachdach-Katalog 2025 führt "
          "dafür ältere Nummern.",
    "en": "Material numbers and PU as per the newer product sheets ({src}); the 2025 flat roof catalogue lists older "
          "numbers for them.",
    "fr": "Numéros de matériel et UE selon les fiches produit plus récentes ({src}) ; le catalogue 2025 indique "
          "d'anciens numéros.",
    "it": "Numeri di materiale e confezioni secondo le schede prodotto più recenti ({src}); il catalogo 2025 riporta "
          "numeri precedenti.",
}
_NUM = re.compile(r"(?<!\d)(\d{6,7})(?!\d)")
_PU_AFTER = r"(?P<sep>,\s*(?:VPE|PU|UE|conf\.|confezione)\s*)(?P<pu>\d{1,3}(?:[.,' ]\d{3})?|\d+)"


@lru_cache(maxsize=1)
def _old_to_new() -> dict[str, dict[str, Any]]:
    """catalogue art. no -> the product sheet row of the same product code, where the numbers differ."""
    out: dict[str, dict[str, Any]] = {}
    # private-label sheets (Sika Sarnafast) share codes with SFS products but have their own numbers: never a successor.
    # A code with two different sheet numbers is ambiguous: skipped.
    own = "r.doc_id NOT LIKE '%private-label%' AND r.doc_id NOT LIKE '%sarnafast%'"
    nums: dict[str, set[str]] = {}
    for r in facts._q(f"SELECT r.code_key, r.material_no FROM product_range r WHERE r.valid = 1 AND {own}"):
        nums.setdefault(r["code_key"], set()).add(str(r["material_no"]))
    for r in facts._q(
        "SELECT a.art_no AS old_no, a.pu AS old_pu, r.code_key, r.product_code, r.material_no, r.pu, r.doc_id, r.page, "
        "r.page_pdf FROM cat_article a JOIN product_range r ON r.code_key = a.code_key "
        # newest document wins from the documents' own dates: only where the sheet is dated after the catalogue
        "JOIN docs dc ON dc.doc_id = a.doc_id JOIN docs ds ON ds.doc_id = r.doc_id "
        f"WHERE r.valid = 1 AND {own} AND a.art_no IS NOT NULL AND r.material_no IS NOT NULL AND a.art_no <> r.material_no "
        "AND dc.doc_date IS NOT NULL AND ds.doc_date IS NOT NULL AND ds.doc_date > dc.doc_date"
    ):
        if len(nums.get(r["code_key"], ())) == 1:
            out.setdefault(str(r["old_no"]), dict(r))
    # an old catalogue number that is some product's current sheet number is not rewritten (ambiguous)
    current = {str(r["material_no"]) for r in facts._q("SELECT material_no FROM product_range WHERE valid = 1")}
    return {k: v for k, v in out.items() if k not in current}


def _sub(text: str, old: str, row: dict[str, Any], lang: Lang) -> str:
    def pu(m: re.Match[str]) -> str:
        val = re.sub(r"[^\d]", "", m.group("pu"))
        if row.get("old_pu") is not None and row.get("pu") is not None and val == str(row["old_pu"]):
            return f"{row['material_no']}{m.group('sep')}{_fmt_int(row['pu'], lang)}"
        return f"{row['material_no']}{m.group('sep')}{m.group('pu')}"

    text = re.sub(rf"(?<!\d){old}{_PU_AFTER}", pu, text)
    return re.sub(rf"(?<!\d){old}(?!\d)", str(row["material_no"]), text)


def apply(d: Draft, lang: Lang) -> Draft:
    table = _old_to_new()
    if not table:
        return d
    # template drafts carry the text in sentences, RAG drafts in claims (rendered later)
    hits = {n for s in [*d.sentences, *(c.text for c in d.claims)] for n in _NUM.findall(s) if n in table}
    if not hits:
        return d
    srcs: list[str] = []
    for old in sorted(hits):
        row = table[old]
        src = facts.source_for(row["doc_id"], row["page"], row["page_pdf"])
        ev = EvidenceItem(
            id=f"N{len(d.evidence) + 1}", kind="row", source=src, table="product_range", score=1.0, row=row,
            text=f"{row['product_code']}: material no. {row['material_no']}, PU {row['pu']}",
        )
        d.evidence.append(ev)
        d.sentences = [_sub(s, old, row, lang) for s in d.sentences]
        for c in d.claims:
            if old in c.text:
                c.text = _sub(c.text, old, row, lang)
                c.evidence_ids.append(ev.id)
                c.quote = (c.quote + " | " if c.quote else "") + ev.text
        if src.label not in srcs:
            srcs.append(src.label)
    d.notes_rendered.append(NOTE[lang].format(src="; ".join(srcs)))  # rendered for template and RAG drafts
    d.notes.append("numbers_from_product_sheet")
    return d
