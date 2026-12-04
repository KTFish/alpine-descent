"""Generic multilingual flat-roof fastening glossary (general trade vocabulary, no SFS facts).

Loaded into the `aliases` table as (term, lang, canon) with an English canonical term. Used for query expansion
(DE/FR/IT question -> English product-sheet vocabulary) and for slot extraction (substrate, component type).

Run alone:  uv run python -m src.sfs_assistant.ingest.aliases
"""

from __future__ import annotations

import sqlite3

# canon -> {lang: [terms]}; the canonical English term is added for 'en' automatically.
GLOSSARY: dict[str, dict[str, list[str]]] = {
    # ---- components
    "fastener": {
        "en": ["screw", "fixing", "anchor", "self-drilling screw", "self-tapping screw"],
        "de": ["Befestiger", "Schraube", "Bohrschraube", "Dachschraube", "Befestigungselement", "Anker"],
        "fr": ["fixation", "vis", "vis autoperceuse", "vis autotaraudeuse", "élément de fixation", "cheville"],
        "it": ["fissaggio", "vite", "vite autoperforante", "vite autofilettante", "elemento di fissaggio"],
    },
    "sleeve": {
        "en": ["tube", "telescopic sleeve", "plastic sleeve"],
        "de": ["Tülle", "Teleskoptülle", "Kunststofftülle", "Hülse", "Dübelhülse"],
        "fr": ["douille", "douille télescopique", "fourreau", "tube plastique"],
        "it": ["boccola", "tassello", "tassello telescopico", "manicotto"],
    },
    "stress plate": {
        "en": ["washer", "plate", "load distribution plate", "pressure plate", "disc"],
        "de": ["Lastverteilteller", "Lastverteilplatte", "Teller", "Unterlegscheibe", "Scheibe", "Druckteller"],
        "fr": ["plaquette de répartition", "plaquette", "rondelle", "plaque de répartition"],
        "it": ["piastra di ripartizione", "piastrina", "rondella", "piastra"],
    },
    "seam fastening": {
        "de": ["Nahtbefestigung", "Randbefestigung"],
        "fr": ["fixation en recouvrement", "fixation en lisière"],
        "it": ["fissaggio in sormonto", "fissaggio lungo il bordo"],
    },
    "field fastening": {
        "de": ["Feldbefestigung", "Flächenbefestigung"],
        "fr": ["fixation en partie courante"],
        "it": ["fissaggio in campo"],
    },
    "induction welding": {
        "de": ["Induktionsschweissen", "Induktionsschweißen", "induktiv verschweissen"],
        "fr": ["soudage par induction"],
        "it": ["saldatura a induzione"],
    },
    # "Brauche ich für isoweld eine Induktionsmaschine?" found no page (loop round 37): the device words
    "induction welding tool": {
        "en": ["induction welder", "induction machine", "induction device", "welding machine", "welding device"],
        "de": ["Induktionsmaschine", "Induktionsgerät", "Induktionsschweißgerät", "Induktionsschweissgerät",
               "Schweißgerät", "Schweissgerät", "Schweißmaschine", "Schweissmaschine"],
        "fr": ["soudeuse", "soudeuse à induction", "appareil à induction", "appareil de soudage"],
        "it": ["saldatrice", "saldatrice a induzione", "apparecchio a induzione", "macchina a induzione"],
    },
    "setting tool": {
        "en": ["installation tool", "screwdriver", "power tool"],
        "de": ["Setzgerät", "Setzwerkzeug", "Schrauber", "Akkuschrauber"],
        "fr": ["outil de pose", "machine de pose", "visseuse"],
        "it": ["utensile di posa", "avvitatore"],
    },
    "drill bit": {
        "de": ["Bohrer", "Bohrkrone"],
        "fr": ["foret", "mèche"],
        "it": ["punta", "punta da trapano"],
    },
    # ---- substrates
    "steel deck": {
        "en": ["steel", "trapezoidal steel", "profiled steel deck", "metal deck", "steel sheet"],
        "de": ["Stahltrapezblech", "Trapezblech", "Stahl", "Stahlblech", "Stahlprofilblech"],
        "fr": ["tôle d'acier", "tôle acier nervurée", "bac acier", "acier", "tôle"],
        "it": ["lamiera", "lamiera grecata", "lamiera d'acciaio", "acciaio"],
    },
    "concrete": {
        "en": ["reinforced concrete", "structural concrete"],
        "de": ["Beton", "Stahlbeton"],
        "fr": ["béton", "béton armé"],
        "it": ["calcestruzzo", "cemento armato", "calcestruzzo armato"],
    },
    "aerated concrete": {
        "en": ["autoclaved aerated concrete", "AAC", "lightweight concrete"],
        "de": ["Porenbeton", "Gasbeton", "Leichtbeton"],
        "fr": ["béton cellulaire"],
        "it": ["calcestruzzo cellulare", "calcestruzzo aerato"],
    },
    "pumice concrete": {
        "de": ["Bimsbeton", "Bims"],
        "fr": ["béton de ponce"],
        "it": ["calcestruzzo di pomice"],
    },
    "timber": {
        "en": ["wood", "wooden deck", "plywood", "OSB", "timber deck", "boarding"],
        "de": ["Holz", "Holzschalung", "Sperrholz", "Brettschalung", "Holzwerkstoff"],
        "fr": ["bois", "voligeage", "contreplaqué", "panneau OSB"],
        "it": ["legno", "tavolato", "compensato", "pannello OSB"],
    },
    "hardboard": {
        "en": ["cover board", "roof board", "cement board", "gypsum board", "fibre cement board"],
        "de": ["Hartplatte", "Deckplatte", "Zementplatte", "Gipsfaserplatte", "Trägerplatte"],
        "fr": ["panneau dur", "panneau de couverture", "plaque de ciment", "panneau support"],
        "it": ["pannello rigido", "lastra cementizia", "pannello di copertura"],
    },
    # ---- roof build-up
    "membrane": {
        "en": ["waterproofing membrane", "roofing membrane", "waterproofing", "sheet"],
        "de": ["Dachbahn", "Abdichtungsbahn", "Abdichtung", "Kunststoffbahn", "Bahn"],
        "fr": ["membrane", "membrane d'étanchéité", "étanchéité", "lé"],
        "it": ["membrana", "manto impermeabile", "impermeabilizzazione", "telo"],
    },
    "bituminous membrane": {
        "en": ["bitumen", "torch-on membrane", "torched membrane"],
        "de": ["Bitumenbahn", "Bitumen", "Schweissbahn"],
        "fr": ["membrane bitumineuse", "bitume", "membrane soudée"],
        "it": ["membrana bituminosa", "bitume", "guaina bituminosa"],
    },
    "torched application": {
        "en": ["torch", "torching", "open flame"],
        "de": ["geflämmt", "flämmen", "Flamme", "aufschweissen"],
        "fr": ["chalumeau", "soudé au chalumeau", "flamme"],
        "it": ["a fiamma", "fiamma", "sfiammatura"],
    },
    "insulation": {
        "en": ["thermal insulation", "insulation board", "mineral wool", "PIR", "EPS", "XPS"],
        "de": ["Dämmung", "Wärmedämmung", "Dämmplatte", "Dämmstoff", "Mineralwolle"],
        "fr": ["isolant", "isolation", "isolation thermique", "panneau isolant", "laine minérale"],
        "it": ["isolamento", "isolante", "pannello isolante", "lana minerale"],
    },
    "vapour control layer": {
        "en": ["vapour barrier", "vapor barrier", "VCL"],
        "de": ["Dampfsperre", "Dampfbremse"],
        "fr": ["pare-vapeur"],
        "it": ["barriera al vapore", "freno al vapore"],
    },
    "flat roof": {
        "de": ["Flachdach"],
        "fr": ["toit plat", "toiture plate", "toiture-terrasse", "étanchéité"],
        "it": ["tetto piano", "copertura piana"],
    },
    # ---- installation parameters
    "pre-drill": {
        "en": ["predrill", "pre-drilling", "pilot hole", "drill hole"],
        "de": ["vorbohren", "Vorbohrung", "Bohrloch", "vorgebohrt"],
        "fr": ["pré-percer", "pré-perçage", "avant-trou", "trou de perçage"],
        "it": ["preforare", "preforo", "foro pilota", "preforatura"],
    },
    "build-up thickness": {
        "en": ["clamping length", "CL", "thickness", "roof build-up", "insulation thickness", "fastening thickness"],
        "de": ["Aufbaudicke", "Klemmlänge", "Klemmdicke", "Dicke", "Dämmstoffdicke", "Dachaufbau"],
        "fr": ["épaisseur", "épaisseur à fixer", "longueur de serrage", "épaisseur d'isolant", "complexe"],
        "it": ["spessore", "spessore del pacchetto", "lunghezza di serraggio", "spessore isolante"],
    },
    "setting depth": {
        "en": ["embedment depth", "anchorage depth", "penetration depth", "SD"],
        "de": ["Setztiefe", "Einschraubtiefe", "Verankerungstiefe"],
        "fr": ["profondeur d'ancrage", "profondeur de pose"],
        "it": ["profondità di posa", "profondità di ancoraggio"],
    },
    "pull-out": {
        "en": ["pull-out value", "pull-out resistance", "withdrawal", "tensile load"],
        "de": ["Auszugswert", "Auszug", "Ausziehwert", "Auszugsfestigkeit"],
        "fr": ["arrachement", "valeur d'arrachement", "résistance à l'arrachement"],
        "it": ["estrazione", "valore di estrazione", "resistenza all'estrazione"],
    },
    "pull-through": {
        "en": ["pull-through value", "pull-over", "pull-over value"],
        "de": ["Durchziehwert", "Durchzugswert", "Durchknöpfwert", "Durchknöpfen"],
        "fr": ["déboutonnage", "valeur de déboutonnage", "passage à travers"],
        "it": ["sfilamento", "valore di sfilamento", "passaggio attraverso"],
    },
    "design value": {
        "de": ["Bemessungswert"],
        "fr": ["valeur de calcul"],
        "it": ["valore di progetto"],
    },
    "characteristic value": {
        "de": ["charakteristischer Wert"],
        "fr": ["valeur caractéristique"],
        "it": ["valore caratteristico"],
    },
    "wind load": {
        "en": ["wind uplift", "wind suction"],
        "de": ["Windlast", "Windsog", "Windsogsicherung"],
        "fr": ["charge de vent", "arrachement au vent", "effet du vent"],
        "it": ["carico del vento", "azione del vento"],
    },
    "fastener spacing": {
        "en": ["fastener distance", "spacing", "edge distance"],
        "de": ["Befestigerabstand", "Abstand", "Randabstand"],
        "fr": ["entraxe", "espacement des fixations", "distance"],
        "it": ["interasse", "distanza tra i fissaggi", "distanza"],
    },
    "length": {
        "de": ["Länge"],
        "fr": ["longueur"],
        "it": ["lunghezza"],
    },
    "diameter": {
        "de": ["Durchmesser"],
        "fr": ["diamètre"],
        "it": ["diametro"],
    },
    "material number": {
        "en": ["article number", "item number", "part number", "mat. no."],
        "de": ["Materialnummer", "Artikelnummer", "Art.-Nr.", "Mat.-Nr."],
        "fr": ["numéro d'article", "n° d'article", "référence"],
        "it": ["numero articolo", "codice articolo", "n. articolo"],
    },
    "packaging unit": {
        "en": ["PU", "pack size", "box quantity"],
        "de": ["Verpackungseinheit", "VE", "Packungsgrösse"],
        "fr": ["unité d'emballage", "conditionnement", "UE"],
        "it": ["unità di imballaggio", "confezione"],
    },
    # ---- materials / corrosion
    "stainless steel": {
        "en": ["stainless", "A2", "A4"],
        "de": ["Edelstahl", "rostfrei", "nichtrostend"],
        "fr": ["acier inoxydable", "inox"],
        "it": ["acciaio inossidabile", "inox"],
    },
    "carbon steel": {
        "en": ["galvanised steel", "coated carbon steel"],
        "de": ["Kohlenstoffstahl", "C-Stahl", "verzinkter Stahl"],
        "fr": ["acier au carbone", "acier zingué"],
        "it": ["acciaio al carbonio", "acciaio zincato"],
    },
    "corrosion": {
        "en": ["corrosion protection", "corrosive environment"],
        "de": ["Korrosion", "Korrosionsschutz", "korrosiv"],
        "fr": ["corrosion", "protection anticorrosion"],
        "it": ["corrosione", "protezione dalla corrosione"],
    },
    "polyamide": {"en": ["PA", "PA6", "nylon"], "de": ["Polyamid"], "fr": ["polyamide"], "it": ["poliammide"]},
    "polypropylene": {"en": ["PP"], "de": ["Polypropylen"], "fr": ["polypropylène"], "it": ["polipropilene"]},
    # ---- documents / commercial
    "warranty": {
        "en": ["guarantee"],
        "de": ["Garantie", "Gewährleistung"],
        "fr": ["garantie"],
        "it": ["garanzia"],
    },
    "declaration of performance": {
        "en": ["DoP"],
        "de": ["Leistungserklärung"],
        "fr": ["déclaration des performances"],
        "it": ["dichiarazione di prestazione"],
    },
    "approval": {
        "en": ["certificate", "certification"],
        "de": ["Zulassung", "Zertifikat"],
        "fr": ["agrément", "certificat", "homologation"],
        "it": ["omologazione", "certificato", "benestare"],
    },
    "price": {
        "en": ["cost", "quote"],
        "de": ["Preis", "Kosten", "Angebot"],
        "fr": ["prix", "coût", "tarif"],
        "it": ["prezzo", "costo", "listino"],
    },
    "product sheet": {
        "en": ["data sheet", "technical data sheet"],
        "de": ["Produktdatenblatt", "Datenblatt", "Produktblatt"],
        "fr": ["fiche produit", "fiche technique"],
        "it": ["scheda prodotto", "scheda tecnica"],
    },
    "catalogue": {"en": ["catalog"], "de": ["Katalog"], "fr": ["catalogue"], "it": ["catalogo"]},
    "installation instructions": {
        "en": ["installation recommendations", "mounting instructions", "operating instructions"],
        "de": ["Montageanleitung", "Verarbeitungshinweise", "Bedienungsanleitung", "Montagehinweise"],
        "fr": ["instructions de pose", "notice de montage", "mode d'emploi"],
        "it": ["istruzioni di montaggio", "istruzioni di posa", "istruzioni d'uso"],
    },
}


def rows() -> list[tuple[str, str, str]]:
    out: dict[tuple[str, str], str] = {}
    for canon, by_lang in GLOSSARY.items():
        out.setdefault((canon.lower(), "en"), canon)
        for lang, terms in by_lang.items():
            for t in terms:
                out.setdefault((t.lower(), lang), canon)
    return [(term, lang, canon) for (term, lang), canon in sorted(out.items())]


def load(con: sqlite3.Connection) -> int:
    data = rows()
    with con:
        con.execute("DELETE FROM aliases")
        con.executemany("INSERT OR IGNORE INTO aliases(term, lang, canon) VALUES (?,?,?)", data)
    return len(data)


def main() -> None:
    from ..config import SETTINGS
    from . import schema

    con = schema.connect(SETTINGS.db_path, create=True)
    print(f"aliases loaded: {load(con)}")


if __name__ == "__main__":
    main()
