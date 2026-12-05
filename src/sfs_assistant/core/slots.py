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
    "steel": ("stahl", "trapez", "steel", "acier", "tôle", "tole", "acciaio", "lamiera", "metal deck", "stahlblech", "blech",
              "sheet thickness", "épaisseur de tôle", "épaisseur de la tôle"),  # bare "Blech" (loop round 28)
    "concrete": ("beton", "concrete", "béton", "calcestruzzo", "cemento"),
    "aerated": ("porenbeton", "gasbeton", "aerated", "cellulaire", "cellulare", "ytong"),
    "timber": ("holz", "wood", "timber", "bois", "legno", "osb", "sperrholz", "plywood", "schalung", "brett"),
    "hardboard": ("aquapanel", "densdeck", "fermacell", "solarrock", "hardboard", "deckplatte", "cover board",
                  "hartplatte", "panneau dur", "pannello rigido"),  # our own clarify names "Hartplatte" (round 72)
}
SYSTEMS = {"isofast": "isofast", "isotak": "isotak", "isoweld": "isoweld"}
MEMBRANES = ("pvc", "tpo", "fpo", "epdm", "bitumen", "bituminös", "bitume", "bituminoso")
BOARDS = ("aquapanel", "densdeck", "fermacell", "powerpanel", "solarrock")

_BUILDUP = re.compile(
    r"(\d{2,3})\s*mm\s*(?:[\w']+\s+){0,2}?(?:d'|di\s+|de\s+)?(?:aufbau|dachaufbau|build[- ]?up|aufbaudicke|[a-zäöüß]*dämmung|insulation|isolant|isolamento|eps|xps|pir|pur|mineralwolle|steinwolle|glaswolle|laine|lana|"
    r"épaisseur|spessore|klemmlänge|cl\b)|(?:aufbau|build[- ]?up|cl|klemmlänge|dämmstärke|épaisseur|spessore|pacchetto|complexe|"
    # the insulation word first ("con isolamento 160 mm" was refused, loop round 58)
    r"isolamento|isolation|isolant|insulation|[a-zäöüß]*dämmung|eps|xps|pir|pur|mineralwolle|steinwolle)"
    r"\D{0,15}(\d{2,3})\s*mm"
    # bare number right after the term, no unit: "Aufbau 150", "CL 125" (not part of a code or a longer number)
    r"|\b(?:aufbau|dachaufbau|build[- ]?up|klemmlänge|cl|épaisseur|spessore|[a-zäöüß]*dämmung|insulation|isolant|"
    r"isolamento)\s*(?:von|of|de|di|=|:)?\s*([1-9]\d{1,2})(?![\d×x]|[,.]\d)"  # "Dämmung 200" (round 73), not "035" (WLG)
    # site German: "140er Dämmung", "200er Aufbau"
    r"|\b(\d{2,3})er\s*(?:[a-zäöüß]*dämmung|aufbau|dachaufbau|isolierung|platte)"
    # "Welche Länge IR2-4,8 für 200 mm auf Holz?": a thickness followed by the substrate is the build-up (loop round
    # 23: the writer answered "200 mm"); the substrate word must follow, "für 15 mm Schalung" stays a deck thickness
    r"|\b(?:für|for|pour|per|bei|at|à|a|con)\s+(\d{2,3})\s*mm\s+(?:auf|on|sur|su)\s+(?:dem\s+|der\s+|the\s+|le\s+|la\s+|du\s+)?"
    r"(?:holz|beton|stahl|trapez|porenbeton|timber|wood|concrete|steel|bois|béton|tôle|bac|legno|calcestruzzo|lamiera|"
    r"hartplatte|hardboard|aquapanel|fermacell)"
    # "isofast auf Holz 22 mm Schalung, welche Schraube bei 160 mm?": a bare "bei N mm" closing the question
    # (loop round 26); a deck/board thickness names its noun ("22 mm Schalung") and does not end the question
    r"|\b(?:bei|at|à|con|with|avec|mit)\s+(\d{2,3})\s*mm\s*[?!.]*\s*$"  # "mit": loop round 52
    # "Welche Schraube für Stahltrapez 0,88 mm, isotak, 240 mm?": a bare thickness after a comma closing the
    # question (loop round 70); 40 mm and more, so a deck or board thickness is not taken
    # (not the decimal comma of "bac acier de 0,75 mm ?", read as CL 75 mm, fresh v3)
    r"|(?<!\d),\s*(\d{3}|[4-9]\d)\s*mm\s*[?!.]*\s*$"
    # "Welche Länge FI-R-20n für 95 mm?": a length asked FOR a thickness closing the question (loop round 41 refused)
    r"|(?:welche länge|what length|which length|quelle longueur|quale lunghezza)\b.{0,40}?"
    r"\b(?:für|for|pour|per)\s+(\d{2,3})\s*mm\s*[?!.]*\s*$",
    re.IGNORECASE,
)

# definitional questions are general, even when they name CL ("Was heißt CL in der Tabelle?" got a CL clarify)
_DEFINE = re.compile(
    r"was (?:heißt|heisst|bedeutet)|was ist (?:mit )?.{0,25}gemeint|wofür steht|wofuer steht|"  # "Wofür steht CL?" (round 48)
    r"what (?:does|is meant by) .{0,30}(?:mean|stand for)|"
    r"\bmeaning of\b|que (?:signifie|veut dire)|cosa (?:significa|vuol dire)|che cosa si intende|"
    # "Was ist eine Klemmlänge?" got the sizing clarify (loop round 24)
    # "Qu'est-ce que la longueur de serrage?" got the sizing clarify (loop round 107)
    r"^\W*(?:was ist (?:eine?|die|der|das)|what is (?:a|an|the)|qu'est[- ]ce qu'une?|qu'est[- ]ce que (?:la|le|l')|"
    r"(?:che )?cos'è (?:una?|la|il|lo|l'))\s*"
    r"(?:klemmlänge|clamping length|longueur de serrage|lunghezza di serraggio|cl|setztiefe|setting depth|"
    # "Was ist ein Lastverteilteller?" got the sizing clarify (loop round 58)
    r"lastverteilteller|teller|tülle|stress plate|sleeve|plaquette(?: de répartition)?|douille|boccola|piastra|"
    r"setzgerät|installation tool)\W*$",
    re.I,
)
# "what does X mean / stand for" about anything (a suffix, a letter, an abbreviation): the router must not turn it
# into a lookup ("Was bedeutet das n bei RP50n?" got the length range, loop round 47)
_DEFINE_ANY = re.compile(
    r"was (?:heißt|heisst|bedeutet|steht)|wofür steht|what does .{0,40}(?:mean|stand for)|what is meant by|"
    r"que (?:signifie|veut dire)|cosa (?:significa|vuol dire)|che cosa (?:significa|indica)",
    re.I,
)
# tools and bits are installation questions, not selection ("Welche Bits brauche ich für die BS-4,8?")
_TOOL = re.compile(
    r"\bbits?\b|\bembouts?\b|\binsert[oi]\b|setzger|werkzeug|schrauber|\btools?\b|\boutils?\b|attrezz|avvitatore|visseuse|"
    # "Brauche ich für isoweld eine spezielle Schweißmaschine?" got the sizing clarify (loop round 25)
    r"maschine|machines?\b|macchin|schweißger|schweissger|welding (?:unit|device|tool)|soudeuse|saldatrice",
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
                                # "IR2-M-4,8x100 magaziniert, wieviel pro Karton?" was refused (loop round 54)
                                r"(?:pro|je|im|per|in einer|in der|in einem|in a|par|dans un|in un|per) (?:karton|packung|schachtel|box|carton|scatola|confezione)|wie ?viel\w* (?:sind )?(?:im|pro|in)|"
                                r"codice|länge|lengths?|longueur|lunghezz|verpackungseinheit|\bve\b|\bpu\b|"
                                r"packaging|bis zu welcher", re.I)),
    # plates/washers too ("Welche Unterlegscheibe für isofast auf Holz mit 120 mm?" refused, loop round 20)
    ("selection", re.compile(r"welche[rnms]? (?:tülle|schraube|befestiger|tia|länge|teller|unterlegscheibe|scheibe)|"
                             r"which (?:sleeve|screw|fastener|length|plate|stress plate|washer)|"
                             r"quelle (?:douille|vis|longueur|plaquette|rondelle)|"
                             r"quale (?:boccola|vite|lunghezza|piastra|rondella)|brauche ich|"
                             r"quali (?:boccole|viti|piastre|rondelle)|quelles (?:douilles|vis|plaquettes)|"
                             r"which (?:sleeves|screws|fasteners|plates)|welche (?:tüllen|schrauben|teller)\b|"
                             # "Je cherche une vis pour tôle d'acier 0,63 mm" was general (loop round 21)
                             r"(?:une|des) vis pour|una vite per|(?:a|any) screw for|"
                             r"aufbau|build[- ]?up|stress plate|lastverteilteller", re.I)),
    ("compatibility", re.compile(r"passt|fits?\b|compatib|kombinier|verwenden auf|use (?:it |this )?on|"
                                 r"geeignet|suitable|convient|adatt|va bene|darf ich|can i use", re.I)),
    ("installation", re.compile(r"drehzahl|rpm|u/min|tours?[ /]*(?:par )?min|gerät|tool|schrauber|vorbohr|pre-?drill|percer|forare|"
                                # "einsetzen" = use (loop round 56: "isotak auf Holz einsetzen?" was typed installation)
                                r"(?<!ein)setzen|install|montage|posa|flamme|flame|torch", re.I)),
]


_MATERIAL = re.compile(
    r"edelstahl\w*|kohlenstoffstahl\w*|\w*stahlschraube\w*|stainless(?:[- ]steel)?|carbon[- ]steel|"
    r"acier (?:au carbone|carbone|inoxydable|inox)|inox\w*|acciaio (?:al carbonio|carbonio|inox\w*|inossidabile)|"
    # "vis acier carbone" / "viti in acciaio" (C17 SY-086 read a steel deck): the screw's material, not the deck
    r"(?:vis|viti|vite|schrauben?|screws?)\s+(?:en\s+|in\s+|aus\s+|d'|di\s+)?(?:acier|acciaio|stahl|steel)",
    re.I,
)
_REINFORCED = re.compile(r"stahl-?beton\w*|stahlbetondecke\w*|reinforced concrete|béton armé|cemento armato|"
                         r"calcestruzzo armato", re.I)
# wood-fibre insulation boards contain "holz" / "wood" but are not a timber deck (loop round 56)
_WOOD_FIBRE = re.compile(r"holz(?:weich)?faser\w*|weichfaser\w*|wood ?fib(?:re|er)\w*|fibre de bois|fibra di legno|"
                         # special concretes: not the sheets' "concrete" (loop round 60), see applicability._OTHER_SUB
                         r"spannbeton\w*|hohldiel\w*|hohlkammer\w*|leichtbeton\w*|prestressed concrete|hollow[- ]core\w*|"
                         r"lightweight concrete|béton précontraint|béton léger|calcestruzzo (?:precompresso|leggero)", re.I)
SLEEVE_WORD = re.compile(r"tülle|\bsleeve|douille|boccol|hülse")
# "TS-6,0 Bohrdurchmesser in Porenbeton?" was general and got the applicability line (loop round 25)
_PREDRILL = re.compile(r"vorbohr|pre-?drill|pré-?perç|percer|preforar|pre-?forar|bohrdurchmesser|bohrloch|"
                       r"drill(?:ing)? (?:hole|diameter|bit size)|diamètre de perçage|diametro (?:del |di )?for", re.I)


_CM = re.compile(r"\b(\d{1,2}(?:[,.]5)?)\s*cm\b", re.I)


def cm_to_mm(text: str) -> str:
    """"18 cm Dämmung" -> "180 mm Dämmung" (loop round 64: site people give build-ups in cm)."""
    return _CM.sub(lambda m: f"{round(float(m.group(1).replace(',', '.')) * 10)} mm", text)


def extract(text: str, slots: Slots) -> Slots:
    low = text.lower()
    # aerated concrete first: "porenbeton" contains "beton"
    # fastener materials are not substrates: "Edelstahlschraube", "stainless steel", "acier inox" said nothing about
    # a steel deck (it made the substrate "steel" for an Aquapanel question)
    sub_text = _WOOD_FIBRE.sub(" ", _MATERIAL.sub(" ", low))
    # reinforced concrete is concrete ("Stahlbeton, Aufbau 260 mm" read "stahl" and got steel-deck rows, round 57)
    sub_text = _REINFORCED.sub(" beton ", sub_text)
    # a concrete strength class alone names the substrate ("DT-4,8 auch für C50/60?" refused, loop round 68)
    sub_text = re.sub(r"\bc\d{1,2}/\d{1,3}\b", " beton ", sub_text)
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
    m = _BUILDUP.search(cm_to_mm(text))
    if m:
        slots.build_up_mm = int(next(g for g in m.groups() if g))
    s = _LAYERS.search(cm_to_mm(text))
    if s and _LAYER_WORD.search(text):
        # "2 Lagen Dämmung, 100 + 80 mm": the layers add up to the build-up (loop round 83 asked for it)
        slots.build_up_mm = sum(int(g) for g in s.groups() if g)
    return slots


_LAYERS = re.compile(r"\b([1-9]\d{1,2})\s*(?:mm)?\s*\+\s*([1-9]\d{1,2})\s*(?:mm)?(?:\s*\+\s*([1-9]\d{1,2})\s*mm)?"
                     r"(?![\d,.])")
_LAYER_WORD = re.compile(r"lage|schicht|dämm|layer|insulation|couche|isolant|strat|isolamento|aufbau|build", re.I)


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
    text = cm_to_mm(text)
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
