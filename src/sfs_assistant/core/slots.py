"""Deterministic slot extraction (substrate, system, build-up thickness, membrane, board) and question typing.

Generic multilingual vocabulary only; no SFS document facts.
"""

from __future__ import annotations

import re
from typing import Literal

from .types import Slots

QType = Literal[
    "matno_lookup",  # what is article/material no. X / which product has number N
    "range_lookup",  # lengths available, longest/shortest, material no. of a given length, packaging unit
    "selection",  # which sleeve/fastener/length for a build-up/substrate
    "compatibility",  # does X fit Y / can I use X on substrate S
    "values",  # pull-out / pull-through / load values
    "installation",  # rpm, tools, pre-drilling, how to install
    "general",  # differences, descriptions, what is X
]

SUBSTRATES: dict[str, tuple[str, ...]] = {
    "steel": ("stahl", "trapez", "steel", "acier", "tôle", "tole", "acciaio", "lamiera", "metal deck", "stahlblech"),
    "concrete": ("beton", "concrete", "béton", "calcestruzzo", "cemento"),
    "aerated": ("porenbeton", "gasbeton", "aerated", "cellulaire", "cellulare", "ytong"),
    "timber": ("holz", "wood", "timber", "bois", "legno", "osb", "sperrholz", "plywood", "schalung", "brett"),
    "hardboard": ("aquapanel", "densdeck", "fermacell", "solarrock", "hardboard", "deckplatte", "cover board"),
}
SYSTEMS = {"isofast": "isofast", "isotak": "isotak", "isoweld": "isoweld"}
MEMBRANES = ("pvc", "tpo", "fpo", "epdm", "bitumen", "bituminös", "bitume", "bituminoso")
BOARDS = ("aquapanel", "densdeck", "fermacell", "powerpanel", "solarrock")

_BUILDUP = re.compile(
    r"(\d{2,3})\s*mm\s*(?:[\w']+\s+){0,2}?(?:d'|di\s+|de\s+)?(?:aufbau|dachaufbau|build[- ]?up|aufbaudicke|[a-zäöüß]*dämmung|insulation|isolant|isolamento|eps|xps|pir|pur|mineralwolle|steinwolle|glaswolle|laine|lana|"
    r"épaisseur|spessore|klemmlänge|cl\b)|(?:aufbau|build[- ]?up|cl|klemmlänge|dämmstärke|épaisseur|spessore|pacchetto|complexe)"
    r"\D{0,15}(\d{2,3})\s*mm"
    # bare number right after the term, no unit: "Aufbau 150", "CL 125" (not part of a code or a longer number)
    r"|\b(?:aufbau|dachaufbau|build[- ]?up|klemmlänge|cl|épaisseur|spessore)\s*(?:von|of|de|di|=|:)?\s*(\d{2,3})(?![\d×x]|[,.]\d)"
    # site German: "140er Dämmung", "200er Aufbau"
    r"|\b(\d{2,3})er\s*(?:[a-zäöüß]*dämmung|aufbau|dachaufbau|isolierung|platte)",
    re.IGNORECASE,
)

# definitional questions are general, even when they name CL ("Was heißt CL in der Tabelle?" got a CL clarify)
_DEFINE = re.compile(
    r"was (?:heißt|heisst|bedeutet)|was ist (?:mit )?.{0,25}gemeint|what (?:does|is meant by) .{0,30}(?:mean|stand for)|"
    r"\bmeaning of\b|que (?:signifie|veut dire)|cosa (?:significa|vuol dire)|che cosa si intende",
    re.I,
)
# tools and bits are installation questions, not selection ("Welche Bits brauche ich für die BS-4,8?")
_TOOL = re.compile(
    r"\bbits?\b|\bembouts?\b|\binsert[oi]\b|setzger|werkzeug|schrauber|\btools?\b|\boutils?\b|attrezz|avvitatore|visseuse",
    re.I,
)

_QTYPE_PATTERNS: list[tuple[QType, re.Pattern[str]]] = [
    ("matno_lookup", re.compile(r"artikelnummer|art\.?-?nr|bezeichnung für|designation|désignation|codice articolo|"
                                r"what is (?:article|item) (?:no|number)", re.I)),
    ("values", re.compile(r"auszug|ausreiß|pull[- ]?out|pull[- ]?through|durchzug|arrachement|estrazione|"
                          r"\bkn\b|tragfähig|resistance|résistance|resistenza|bemessungswert|design value", re.I)),
    ("range_lookup", re.compile(r"materialnummer|material (?:no|number)|mat\.?[\s-]?nr|numéro (?:de )?matériel|"
                                r"stück (?:im|pro|per) (?:karton|packung|paket)|wie viele? stück|how many (?:pieces|pcs)|"
                                r"pieces per (?:box|pack)|pcs per|par carton|combien de pi|pezzi per|quanti pezzi|"
                                r"codice|länge|lengths?|longueur|lunghezz|verpackungseinheit|\bve\b|\bpu\b|"
                                r"packaging|bis zu welcher", re.I)),
    ("selection", re.compile(r"welche[rnms]? (?:tülle|schraube|befestiger|tia|länge)|which (?:sleeve|screw|fastener|length)|"
                             r"quelle (?:douille|vis|longueur)|quale (?:boccola|vite|lunghezza)|brauche ich|"
                             r"aufbau|build[- ]?up|stress plate|lastverteilteller", re.I)),
    ("compatibility", re.compile(r"passt|fits?\b|compatib|kombinier|verwenden auf|use (?:it |this )?on|"
                                 r"geeignet|suitable|convient|adatt|va bene|darf ich|can i use", re.I)),
    ("installation", re.compile(r"drehzahl|rpm|u/min|gerät|tool|schrauber|vorbohr|pre-?drill|percer|forare|"
                                r"setzen|install|montage|posa|flamme|flame|torch", re.I)),
]


_MATERIAL = re.compile(
    r"edelstahl\w*|kohlenstoffstahl\w*|\w*stahlschraube\w*|stainless(?:[- ]steel)?|carbon[- ]steel|"
    r"acier (?:au carbone|carbone|inoxydable|inox)|inox\w*|acciaio (?:al carbonio|carbonio|inox\w*|inossidabile)|"
    # "vis acier carbone" / "viti in acciaio" (C17 SY-086 read a steel deck): the screw's material, not the deck
    r"(?:vis|viti|vite|schrauben?|screws?)\s+(?:en\s+|in\s+|aus\s+|d'|di\s+)?(?:acier|acciaio|stahl|steel)",
    re.I,
)
SLEEVE_WORD = re.compile(r"tülle|\bsleeve|douille|boccol|hülse")
_PREDRILL = re.compile(r"vorbohr|pre-?drill|pré-?perç|percer|preforar|pre-?forar", re.I)


def extract(text: str, slots: Slots) -> Slots:
    low = text.lower()
    # aerated concrete first: "porenbeton" contains "beton"
    # fastener materials are not substrates: "Edelstahlschraube", "stainless steel", "acier inox" said nothing about
    # a steel deck (it made the substrate "steel" for an Aquapanel question)
    sub_text = _MATERIAL.sub(" ", low)
    for name in ("aerated", *[n for n in SUBSTRATES if n != "aerated"]):
        if any(w in sub_text for w in SUBSTRATES[name]):
            slots.substrate = slots.substrate or name
    for k, v in SYSTEMS.items():
        if k in low:
            slots.system = slots.system or v
    for m in MEMBRANES:
        if re.search(rf"\b{re.escape(m)}", low):
            slots.membrane = slots.membrane or m
    for b in BOARDS:
        if b in low:
            slots.board = slots.board or b
    m = _BUILDUP.search(text)
    if m:
        slots.build_up_mm = int(next(g for g in m.groups() if g))
    return slots


def qtype(text: str) -> QType:
    # pre-drilling is an installation question even when phrased "brauche ich ... vorbohren?" (no CL needed)
    if _PREDRILL.search(text):
        return "installation"
    if _DEFINE.search(text):
        return "general"
    # "Gibt es für Holz eine vormontierte Kombination?" -> the selection tables (sets are marked there)
    if re.search(r"vormontiert|pre-?assembled|prémont|premontat", text, re.I) and re.search(
            r"kombination|combination|combinaison|combinazione|set\b|kit\b", text, re.I):
        return "selection"
    if _TOOL.search(text) and not _BUILDUP.search(text):
        return "installation"
    # a build-up thickness makes it a selection question ("Tüllenlänge für 250 mm Aufbau"), even if "länge" occurs
    if _BUILDUP.search(text) and not _QTYPE_PATTERNS[0][1].search(text):
        return "selection"
    # "what clamping length?" asks for a combination's CL range -> selection (needs both lengths)
    if re.search(r"clamping length|klemmlänge|longueur de serrage|lunghezza di serraggio|\bcl\b", text, re.I):
        return "selection"
    for name, pat in _QTYPE_PATTERNS:
        if pat.search(text):
            return name
    return "general"
