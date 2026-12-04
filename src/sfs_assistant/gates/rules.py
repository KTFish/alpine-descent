"""G1: deterministic scope rules. High precision only; the LLM gate (G3) is the backstop.

Categories:
- commercial: price, price list, discount, EAN/GTIN/barcode, stock, delivery time, ordering, web shop
- wind_load_design: building-level wind-load / fastener-density calculation (Roof Calculator's job)
- third_party_product: does SFS supply insulation / membranes / boards (non-fastening goods)
- off_topic: nothing about roofs, fastening, SFS products
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..core.types import RefusalCategory


@dataclass
class RuleHit:
    category: RefusalCategory
    pattern: str
    # soft = ambiguous wording ("lieferbar?", "can I still order it?") that often asks whether a product exists:
    # the pipeline refuses on a soft hit only if the G3 router agrees. Hard hits (price, EAN, currency) refuse.
    soft: bool = False


_SOFT = re.compile(
    r"^(lieferbar|vorrätig|bestell\w*|order(ing)?|commander|ordinare|in stock|disponibilit\w+ a magazzino)$", re.I
)


_RULES: list[tuple[RefusalCategory, re.Pattern[str]]] = [
    (
        "commercial",
        re.compile(
            r"\b(preis\w*|kostet|kosten|price\w*|cost(s|ing)?|how much|prix|co[uû]te?|tarif\w*|prezz\w*|costa\b|"
            r"listino|rabatt|discount|remise|sconto|angebot|quote|offerta|devis|"
            r"ean|gtin|barcode|strichcode|code[- ]barre|codice a barre|"
            r"lagerbestand|(?:an|auf|am) lager|lagernd|vorrätig|lieferbar|lieferzeit|stock level|in stock|delivery time|lead time|"
            r"délai de livraison|tempi di consegna|disponibilit\w+ a magazzino|bestell\w*|order(ing)?\b|commander|ordinare|"
            r"web ?shop|online[- ]?shop|e-?shop)\b|[€$]|\bchf\b|\beur\b",
            re.IGNORECASE,
        ),
    ),
    (
        "wind_load_design",
        re.compile(
            r"(windsog\w*|windlast\w*|wind ?load|wind uplift (calc|design|load)|charge de vent|carico (del )?vento|"
            r"sollecitazione del vento)"
            r"|((wie ?viele|how many|combien|quanti)\b.{0,40}\b(befestiger|fasteners?|fixations?|fissaggi)\b.{0,20}"
            r"(pro|per|par)\s*(m²|m2|qm|quadratmeter|square))",
            re.IGNORECASE,
        ),
    ),
    (
        "third_party_product",
        re.compile(
            r"\b(liefer\w*|verkauf\w*|supply|supplies|sell|sells|fourni\w*|vend\w*|fornisc\w*|fornit\w*|anbiet\w*|offer)\b"
            r".{0,40}\b(dämm\w*|insulation|isolant\w*|isolament\w*|dachbahn\w*|abdichtungsbahn\w*|membran\w*|"
            r"folie\w*|klebstoff\w*|adhesive|colla)\b",
            re.IGNORECASE,
        ),
    ),
]

_DOMAIN = re.compile(
    r"dach|roof|toit|tetto|befestig|fasten|fix|schraub|screw|vis\b|vite|tülle|sleeve|douille|boccol|teller|plate|"
    r"plaquette|piastr|isofast|isotak|isoweld|sfs|beton|concrete|holz|wood|timber|stahl|steel|membran|dämm|"
    r"insulat|vorbohr|drill|\b[A-Z]{1,5}-\d",
    re.IGNORECASE,
)


def check(question: str) -> RuleHit | None:
    for cat, pat in _RULES:
        m = pat.search(question)
        if m:
            return RuleHit(cat, m.group(0), soft=cat == "commercial" and bool(_SOFT.match(m.group(0).strip())))
    if not _DOMAIN.search(question):
        return RuleHit("off_topic", "no domain term")
    return None
