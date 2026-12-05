"""(c) Grounded refusal / pointer / clarifying-question path.

A refusal is never bare: it names where the information lives (web shop/SAP, Roof Calculator, manufacturer)
and, when the question names a known product, adds the documented facts we *do* hold (with citation),
e.g. the material number for a price question.
"""

from __future__ import annotations

import re

from ..core.types import Claim, EvidenceItem, Lang, RefusalCategory
from ..gates.premise import PremiseResult
from ..i18n import t
from ..retrieval import facts
from .base import Draft
from .template import L, _fmt_mm, _row_evidence

_PRICE_LIST = re.compile(r"preisliste|price ?list|liste de prix|listino", re.I)


def refusal(category: RefusalCategory, question: str, lang: Lang, pr: PremiseResult | None) -> Draft:
    key = "price_list" if category == "commercial" and _PRICE_LIST.search(question) else category
    if category == "meta":
        from ..gates.rules import meta_kind

        key = meta_kind(question) or "meta_hello"
    d = Draft(route="refuse", refusal_category=category, confidence="Hoch")
    d.sentences = [t(key, lang)]
    # Attach documented facts for named, existing products (e.g. material number on a price/EAN question)
    if pr is not None and category == "commercial":
        n = 0
        for r in pr.resolved:
            if not r.exists:
                continue
            rows = facts.product_rows(r.key)
            if not rows:
                continue
            row = rows[0]
            n += 1
            ev = _row_evidence(
                f"E{n}",
                row,
                "product_range",
                L["row"]["en"].format(code=row["product_code"], L=_fmt_mm(row["length_mm"]), no=row["material_no"], pu=row["pu"]),
            )
            txt = {
                "de": f"Die Materialnummer der {row['product_code']} lautet {row['material_no']}",
                "en": f"The material number of {row['product_code']} is {row['material_no']}",
                "fr": f"Le numéro matériel de {row['product_code']} est {row['material_no']}",
                "it": f"Il numero materiale di {row['product_code']} è {row['material_no']}",
            }[lang]
            d.evidence.append(ev)
            d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text, core=False))
            d.sentences.append(f"{txt} ({ev.source.label}).")
            if n >= 2:
                break
    return d


def clarify(lang: Lang, key: str, partial: Draft | None = None) -> Draft:
    if partial is not None:
        partial.clarifying_question = t(key, lang)
        if partial.confidence == "Hoch" and not partial.claims:
            partial.confidence = "Niedrig"
        return partial
    d = Draft(route="clarify", confidence="Niedrig")
    d.clarifying_question = t(key, lang)
    return d


def not_documented(lang: Lang, partial_evidence: list[EvidenceItem] | None = None) -> Draft:
    d = Draft(route="refuse", refusal_category="not_documented", confidence="Niedrig")
    d.sentences = [t("not_documented", lang)]
    if partial_evidence:
        d.evidence = partial_evidence
    return d
