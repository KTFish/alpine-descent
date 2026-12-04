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
    r"(\d{2,3})\s*mm\s*(?:[\w']+\s+){0,2}?(?:aufbau|dachaufbau|build[- ]?up|aufbaudicke|dämmung|insulation|isolant|isolamento|"
    r"épaisseur|spessore|klemmlänge|cl\b)|(?:aufbau|build[- ]?up|cl|klemmlänge|dämmstärke|épaisseur|spessore)"
    r"\D{0,15}(\d{2,3})\s*mm"
    # bare number right after the term, no unit: "Aufbau 150", "CL 125" (not part of a code or a longer number)
    r"|\b(?:aufbau|dachaufbau|build[- ]?up|klemmlänge|cl|épaisseur|spessore)\s*(?:von|of|de|di|=|:)?\s*(\d{2,3})(?![\d×x]|[,.]\d)",
    re.IGNORECASE,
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
    ("selection", re.compile(r"welche (?:tülle|schraube|befestiger|tia|länge)|which (?:sleeve|screw|fastener|length)|"
                             r"quelle (?:douille|vis|longueur)|quale (?:boccola|vite|lunghezza)|brauche ich|"
                             r"aufbau|build[- ]?up|stress plate|lastverteilteller", re.I)),
    ("compatibility", re.compile(r"passt|fits?\b|compatib|kombinier|verwenden auf|use (?:it |this )?on|"
                                 r"geeignet|suitable|convient|adatt|va bene|darf ich|can i use", re.I)),
    ("installation", re.compile(r"drehzahl|rpm|u/min|gerät|tool|schrauber|vorbohr|pre-?drill|percer|forare|"
                                r"setzen|install|montage|posa|flamme|flame|torch", re.I)),
]


def extract(text: str, slots: Slots) -> Slots:
    low = text.lower()
    # aerated concrete first: "porenbeton" contains "beton"
    for name in ("aerated", *[n for n in SUBSTRATES if n != "aerated"]):
        if any(w in low for w in SUBSTRATES[name]):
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
        slots.build_up_mm = int(m.group(1) or m.group(2) or m.group(3))
    return slots


def qtype(text: str) -> QType:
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
