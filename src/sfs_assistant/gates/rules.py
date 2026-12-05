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
            r"web ?shop|online[- ]?shop|e-?shop|"
            # delivery logistics ("Liefert ihr bis Montag nach Zürich?" was off-topic, loop round 44)
            r"liefert ihr|liefern sie|lieferung (?:bis|nach|an)|versand\w*|shipping|ship to|livraison|spedizion\w*|consegna|"
            # contact person / sales rep ("Wer ist mein Ansprechpartner bei SFS?" asked "which product?", round 70)
            r"ansprechpartner\w*|aussendienst\w*|außendienst\w*|sales rep\w*|contact person|interlocuteur|"
            r"commercial sfs|referente|agente)\b"
            r"|[€$]|\bchf\b|\beur\b",
            re.IGNORECASE,
        ),
    ),
    (
        "wind_load_design",
        re.compile(
            r"(windsog\w*|windlast\w*|wind ?load|wind uplift (calc|design|load)|charge de vent|carico (del )?vento|"
            r"sollecitazione del vento)"
            r"|((wie ?viele|how many|combien|quanti)\b.{0,40}\b(befestiger|fasteners?|fixations?|fissaggi)\b.{0,20}"
            r"(pro|per|par)\s*(m²|m2|qm|quadratmeter|square))"
            # fasteners per membrane roll / per roof area is the same layout design ("Wie viele Schrauben pro Rolle
            # Dachbahn?" got a sleeve clarify, loop round 13); "pro Packung / per box" stays a PU question
            r"|((wie ?viele|how many|combien|quanti)\b.{0,40}\b(schrauben|befestiger|screws|fasteners?|vis|viti|"
            r"fixations?|fissaggi)\b.{0,20}\b(pro|per|par|je)\s+(rolle|roll|rouleau|rotolo|dach|roof|toit|tetto|"
            r"dachfläche|fläche|area|surface|superficie))"
            # fastener layout at the roof edge / corner / edge zones is part of the wind-load design ("Wie viel
            # Abstand zur Dachkante?" was answered with the sleeve-tip distance to the deck)
            r"|dachkante|dachrand|attikarand|randzone|eckzone|eckbereich|randbereich|roof edge|edge zone|corner zone|"
            r"corner area|perimeter zone|bord de (la )?toiture|bord du toit|zone de rive|zone d'angle|bordo del tetto|"
            r"zona (di )?bordo|zona d'angolo|zona angolare",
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
    r"insulat|vorbohr|drill|\b[A-Z]{1,5}-\d"
    # hyphen-less codes users type: RP50, TPA50, IR2, FB-S... ("Unterschied RP50 und RP75?" was off-topic)
    r"|\b(?:RP|TPA|IR|IF|IG|ID|FI|BS|DT|TI|TS|LBS|TPR|MW|SBT|SFT|KTL)\d"
    # bare family names and codes with letters after the hyphen ("Posso usare il TIA su lamiera grecata?" and
    # "TIA-T25-6,3x500?" were off-topic), substrates/boards in all four languages, table vocabulary
    # case-sensitive: English "it", "is", "ti" in Italian must not count as product families
    r"|(?-i:\b(?:TIA|TPA|TDA|TI|DT|BS|IR|IR2|LBS|TPR|RP|TS|IW|IT|ZVK|MW|A2|A4)\b)|\b(?:tia|tpa|lbs|tpr|zvk)\b"
    r"|edelstahl|rostfrei|stainless|inox|induktion|induction|schweiß|schweiss|weld|soud|saldat"
    r"|\b[A-Z]{1,5}-[A-Z]{1,4}\d"
    r"|lamiera|grecat|tôle|bac acier|trapez|porenbeton|cellulaire|aerated|béton|calcestruzzo|cemento|"
    r"legno|bois\b|hardboard|panneau|pannello|aquapanel|densdeck|solarrock|bitum|epdm|\btpo\b|\bpvc\b|"
    r"klemml|clamping|serrage|serraggio|matnr|mat\.?-?nr|materialnummer|artikelnummer|pull-?out|auszug",
    re.IGNORECASE,
)


# meta / small talk, only checked when the question has no SFS domain term (see check()):
# greetings, "what can you do / who are you / help", "do you remember / history", thanks
_META: list[tuple[str, re.Pattern[str]]] = [
    ("meta_memory", re.compile(
        r"\b(history|remember|memory|conversation|chat ?verlauf|verlauf|erinnerst|gedächtnis|historique|souviens|"
        r"mémoire|cronologia|ricordi|memoria)\b", re.I)),
    ("meta_about", re.compile(
        r"\b(apertus|which model|what model|welches modell|was für ein modell|quel modèle|quale modello|llm|"
        r"language model|sprachmodell|chatgpt|gpt|how do you work|wie funktionierst du|comment fonctionnes[- ]tu|"
        r"come funzioni)\b", re.I)),
    ("meta_thanks", re.compile(r"^\W*(thanks?|thank you|thx|danke(schön| sehr)?|merci( beaucoup)?|grazie( mille)?)\b", re.I)),
    ("meta_hello", re.compile(
        r"\b(what can you do|what do you do|how can you help|who are you|what are you|help|hilfe|was kannst du|"
        r"wer bist du|wobei kannst du|que peux[- ]tu|que pouvez[- ]vous|qui es[- ]tu|aide|cosa puoi fare|chi sei|aiuto)\b"
        r"|^\W*(hi+|hey+|hello|hallo|yo+|servus|moin|salut|bonjour|ciao|buongiorno|guten (morgen|tag|abend)|"
        r"wassup|what'?s up|sup)\b", re.I)),
]


_THIRD_PARTY_OFFER = re.compile(
    r"\b(?:im angebot|anbiet\w*|liefert\w*|verkauf\w*|führt|habt ihr|haben sie|sell|supply|offer|propose\w*|vend\w*|fornisc\w*)\b"
    r".{0,40}\b(?:dämm\w*|insulation|isolant\w*|isolament\w*|dachbahn\w*|abdichtungsbahn\w*|membran\w*|folie\w*)"
    r"|\b(?:dämm\w*|insulation|isolant\w*|isolament\w*|dachbahn\w*|abdichtungsbahn\w*|membran\w*)\b.{0,25}\b(?:im angebot|anbiet\w*)",
    re.I,
)


_FASTENING = re.compile(r"schraub\w*|befestig\w*|tülle|teller|screw|fastener|sleeve|plate|vis\b|douille|plaquette|fixation|vite|boccola|piastr", re.I)

_SITE = re.compile(r"\b(?:sturm|gewitter|unwetter|storm\w*|thunder\w*|orage\w*|tempesta|temporale|"
                   r"arbeitsschutz|absturzsicherung|fall protection|harness|sicherheitsgurt|helm\b|ppe\b|psa\b)", re.I)
# a sheet or catalogue value next to the weather word keeps it technical ("Windsog" is wind-load design, handled above)
_SPEC_WORDS = re.compile(r"temperatur|temperature|température|\buv\b|verarbeit|processing|sturmsicher|windsog", re.I)



def meta_kind(question: str) -> str | None:
    """i18n key for a small-talk/meta question without any SFS domain term, else None."""
    if _DOMAIN.search(question):
        return None
    return next((k for k, p in _META if p.search(question)), None)


def check(question: str) -> RuleHit | None:
    if _THIRD_PARTY_OFFER.search(question) and not _FASTENING.search(question):
        return RuleHit("third_party_product", "offer of non-fastening goods")
    for cat, pat in _RULES:
        m = pat.search(question)
        if m:
            return RuleHit(cat, m.group(0), soft=cat == "commercial" and bool(_SOFT.match(m.group(0).strip())))
    if _SITE.search(question) and not _SPEC_WORDS.search(question):
        # weather / site safety ("Darf ich bei Sturm noch befestigen?" asked for two product codes, loop round 110)
        return RuleHit("off_topic", "site conditions")
    if not _DOMAIN.search(question):
        kind = meta_kind(question)
        if kind:  # answered with a fixed help text (paths/refusal.py), never by a model
            return RuleHit("meta", kind)
        return RuleHit("off_topic", "no domain term")
    return None
