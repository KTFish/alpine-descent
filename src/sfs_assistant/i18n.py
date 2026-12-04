"""User-facing fixed strings in DE/EN/FR/IT (refusals, pointers, clarifying questions, confidence line).

Generic wording only; no SFS document facts. Facts are inserted from SQL rows with citations.
"""

from __future__ import annotations

from .core.types import Confidence, Lang

CONF_LABEL: dict[Lang, str] = {
    "de": "KI Konfidenz",
    "en": "AI Confidence",
    "fr": "Confiance IA",
    "it": "Confidenza IA",
}
CONF_VALUE: dict[Lang, dict[Confidence, str]] = {
    "de": {"Hoch": "Hoch", "Mittel": "Mittel", "Niedrig": "Niedrig"},
    "en": {"Hoch": "High", "Mittel": "Medium", "Niedrig": "Low"},
    "fr": {"Hoch": "Élevée", "Mittel": "Moyenne", "Niedrig": "Faible"},
    "it": {"Hoch": "Alta", "Mittel": "Media", "Niedrig": "Bassa"},
}


def conf_line(lang: Lang, conf: Confidence) -> str:
    return f"{CONF_LABEL[lang]}: {CONF_VALUE[lang][conf]}"


T: dict[str, dict[Lang, str]] = {
    "commercial": {
        "de": "Preise, Rabatte, EAN/GTIN, Lagerbestand und Lieferzeiten sind in den technischen Unterlagen nicht "
        "enthalten. Bitte im SFS Webshop/SAP nachsehen oder den Innendienst bzw. Ihren SFS-Verkaufskontakt fragen.",
        "en": "Prices, discounts, EAN/GTIN codes, stock levels and delivery times are not part of the technical "
        "documentation. Please check the SFS web shop/SAP or ask SFS sales/customer service.",
        "fr": "Les prix, remises, codes EAN/GTIN, stocks et délais de livraison ne figurent pas dans la documentation "
        "technique. Veuillez consulter la boutique en ligne SFS/SAP ou contacter le service commercial SFS.",
        "it": "Prezzi, sconti, codici EAN/GTIN, disponibilità e tempi di consegna non sono contenuti nella "
        "documentazione tecnica. Consultare il webshop SFS/SAP o rivolgersi al servizio vendite SFS.",
    },
    "price_list": {
        "de": "Eine Preisliste ist in den technischen Unterlagen nicht enthalten (die Kataloge enthalten keine Preise). "
        "Bitte den SFS Webshop oder die Verkaufsorganisation kontaktieren.",
        "en": "There is no price list in the technical documents (the catalogues contain no prices). Please use the "
        "SFS web shop or contact the SFS sales organisation.",
        "fr": "Aucune liste de prix ne figure dans la documentation technique (les catalogues ne contiennent pas de "
        "prix). Veuillez utiliser la boutique en ligne SFS ou contacter le service commercial.",
        "it": "Nella documentazione tecnica non è presente alcun listino prezzi (i cataloghi non contengono prezzi). "
        "Utilizzare il webshop SFS o contattare l'organizzazione di vendita.",
    },
    "wind_load_design": {
        "de": "Eine Windsog-/Windlastbemessung für ein konkretes Gebäude lässt sich aus den Produktunterlagen nicht "
        "ableiten. Bitte den SFS Roof Calculator bzw. den SFS Windlastberechnungsservice nutzen.",
        "en": "A wind-load design for a specific building cannot be derived from the product documentation. Please "
        "use the SFS Roof Calculator or the SFS wind-load calculation service.",
        "fr": "Un dimensionnement au vent pour un bâtiment donné ne peut pas être déduit de la documentation "
        "produit. Veuillez utiliser le SFS Roof Calculator ou le service de calcul des charges de vent SFS.",
        "it": "Un dimensionamento al carico del vento per un edificio specifico non può essere ricavato dalla "
        "documentazione di prodotto. Utilizzare il SFS Roof Calculator o il servizio di calcolo SFS.",
    },
    "third_party_product": {
        "de": "Das dokumentierte SFS Flachdachsortiment umfasst Befestiger, Tüllen, Lastverteilteller und "
        "Setzwerkzeuge – Dämmstoffe oder Dachbahnen gehören nicht dazu. Bitte den jeweiligen Hersteller kontaktieren.",
        "en": "The documented SFS flat-roof range covers fasteners, sleeves, stress plates and installation tools – "
        "not insulation boards or membranes. Please contact the respective manufacturer.",
        "fr": "La gamme SFS documentée pour toitures plates comprend fixations, douilles, plaquettes de répartition "
        "et outils de pose – pas d'isolants ni de membranes. Veuillez contacter le fabricant concerné.",
        "it": "La gamma SFS documentata per tetti piani comprende fissaggi, boccole, piastre di ripartizione e "
        "utensili di posa – non isolanti né membrane. Contattare il rispettivo produttore.",
    },
    "off_topic": {
        "de": "Ich beantworte nur Fragen zur SFS Flachdachbefestigung (Befestiger, Tüllen, Lastverteilteller, "
        "Untergründe, Verarbeitung) auf Basis der SFS-Unterlagen.",
        "en": "I only answer questions about SFS flat-roof fastening (fasteners, sleeves, stress plates, "
        "substrates, installation) based on the SFS documentation.",
        "fr": "Je réponds uniquement aux questions sur la fixation de toitures plates SFS (fixations, douilles, "
        "plaquettes, supports, mise en œuvre) sur la base de la documentation SFS.",
        "it": "Rispondo solo a domande sul fissaggio di tetti piani SFS (fissaggi, boccole, piastre, supporti, "
        "posa) sulla base della documentazione SFS.",
    },
    "not_documented": {
        "de": "Dazu habe ich in den SFS-Unterlagen keine gesicherte Angabe gefunden. Bitte an den SFS "
        "Anwendungstechnik-Support wenden.",
        "en": "I found no reliable information on this in the SFS documents. Please contact SFS technical support.",
        "fr": "Je n'ai trouvé aucune information fiable à ce sujet dans la documentation SFS. Veuillez contacter le "
        "support technique SFS.",
        "it": "Non ho trovato informazioni affidabili al riguardo nella documentazione SFS. Contattare il supporto "
        "tecnico SFS.",
    },
    "error": {
        "de": "Technischer Fehler – keine Antwort möglich. Bitte erneut versuchen.",
        "en": "Technical error – no answer possible. Please try again.",
        "fr": "Erreur technique – aucune réponse possible. Veuillez réessayer.",
        "it": "Errore tecnico – nessuna risposta possibile. Riprovare.",
    },
    # clarifying questions
    "ask_both_codes": {
        "de": "Welche Tülle und welcher Befestiger genau? Bitte beide Produktbezeichnungen oder Artikelnummern "
        "(z. B. von der Verpackung) angeben, dann prüfe ich die Kombination.",
        "en": "Which sleeve and which fastener exactly? Please give both product codes or article numbers (e.g. "
        "from the packaging) and I will check the combination.",
        "fr": "Quelle douille et quelle fixation exactement ? Indiquez les deux désignations ou numéros d'article "
        "(par ex. sur l'emballage) et je vérifierai la combinaison.",
        "it": "Quale boccola e quale fissaggio esattamente? Indicare entrambe le designazioni o i codici articolo "
        "(ad es. dalla confezione) e verificherò la combinazione.",
    },
    "ask_product": {
        "de": "Um welches Produkt geht es genau? Bitte die Produktbezeichnung oder Artikelnummer angeben.",
        "en": "Which product exactly? Please give the product code or article number.",
        "fr": "De quel produit s'agit-il exactement ? Indiquez la désignation ou le numéro d'article.",
        "it": "Di quale prodotto si tratta esattamente? Indicare la designazione o il codice articolo.",
    },
    "ask_buildup": {
        "de": "Wie dick ist der Dachaufbau (Klemmlänge CL in mm)? Dann kann ich die genaue Tüllen- und "
        "Befestigerlänge bestimmen.",
        "en": "What is the build-up thickness (clamping length CL in mm)? Then I can select the exact sleeve and "
        "fastener length.",
        "fr": "Quelle est l'épaisseur du complexe (longueur de serrage CL en mm) ? Je pourrai alors choisir la "
        "longueur exacte de douille et de fixation.",
        "it": "Qual è lo spessore del pacchetto (lunghezza di serraggio CL in mm)? Così posso scegliere la lunghezza "
        "esatta di boccola e fissaggio.",
    },
    "ask_substrate": {
        "de": "Auf welchem Untergrund wird befestigt (Stahltrapezblech, Beton, Holz, Porenbeton, Hartplatte)?",
        "en": "Which substrate are you fastening into (steel deck, concrete, timber, aerated concrete, hardboard)?",
        "fr": "Sur quel support fixez-vous (tôle d'acier, béton, bois, béton cellulaire, panneau dur) ?",
        "it": "Su quale supporto si fissa (lamiera grecata, calcestruzzo, legno, calcestruzzo cellulare, pannello)?",
    },
    "partial_unknown": {
        "de": "Weitere Angaben dazu sind in den Unterlagen nicht dokumentiert.",
        "en": "Further details on this are not documented.",
        "fr": "D'autres précisions ne sont pas documentées.",
        "it": "Ulteriori dettagli non sono documentati.",
    },
}


def t(key: str, lang: Lang) -> str:
    return T[key][lang]
