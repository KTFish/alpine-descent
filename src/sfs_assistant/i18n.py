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
    "foreign_combo": {
        "de": "Kombinationen mit Produkten anderer Hersteller sind in den SFS-Unterlagen nicht dokumentiert; die "
        "Produktdatenblätter nennen nur SFS-Kombinationen. Bitte beim jeweiligen Hersteller bzw. beim SFS "
        "Anwendungstechnik-Support nachfragen.",
        "en": "Combinations with other manufacturers' products are not documented in the SFS documents; the product "
        "sheets name SFS combinations only. Please ask the respective manufacturer or SFS technical support.",
        "fr": "Les combinaisons avec des produits d'autres fabricants ne sont pas documentées dans la documentation SFS ; "
        "les fiches produit ne citent que des combinaisons SFS. Veuillez contacter le fabricant concerné ou le support "
        "technique SFS.",
        "it": "Le combinazioni con prodotti di altri produttori non sono documentate nella documentazione SFS; le schede "
        "prodotto indicano solo combinazioni SFS. Rivolgersi al rispettivo produttore o al supporto tecnico SFS.",
    },
    "foreign_partners": {
        "de": "Dokumentiert ist {p} mit: {lst}",
        "en": "{p} is documented with: {lst}",
        "fr": "{p} est documenté avec : {lst}",
        "it": "{p} è documentato con: {lst}",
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
    # meta / small talk (G1 category "meta": greeting, "what can you do", memory, thanks; no SFS term in the question)
    "meta_hello": {
        "de": "Hallo! Ich bin der SFS Flachdach-Assistent (Apertus). Ich beantworte Fragen zu SFS Befestigern, Tüllen "
        "und Lastverteiltellern für Flachdächer, nur aus den SFS-Unterlagen und immer mit Dokument und Seite: z. B. "
        "welche Tülle und Schraube für einen Aufbau auf Beton, verfügbare Längen und Materialnummern, Vorbohren in "
        "Hartplatten oder ob zwei Produkte zusammenpassen. Preise, Lagerbestand und Bestellungen laufen über den "
        "SFS Webshop, Windlastberechnungen über den Roof Calculator. Beispiel: „Welche Tülle für 250 mm Aufbau auf Beton?“",
        "en": "Hi! I'm the SFS flat-roof fastening assistant (Apertus). I answer questions about SFS fasteners, sleeves "
        "and stress plates for flat roofs, only from the SFS documents and always with document and page: e.g. which "
        "sleeve and screw for a build-up on concrete, available lengths and material numbers, pre-drilling in "
        "hardboards, or whether two products fit together. Prices, stock and orders go through the SFS Webshop, "
        "wind-load calculations through the Roof Calculator. Example: \"Which sleeve for a 250 mm build-up on concrete?\"",
        "fr": "Bonjour ! Je suis l'assistant SFS pour la fixation de toitures plates (Apertus). Je réponds aux questions "
        "sur les fixations, douilles et plaquettes SFS, uniquement à partir de la documentation SFS et toujours avec "
        "document et page : p. ex. quelle douille et quelle vis pour un complexe sur béton, longueurs et numéros "
        "matériel disponibles, pré-perçage des panneaux durs, compatibilité de deux produits. Prix, stock et commandes : "
        "Webshop SFS ; calcul au vent : Roof Calculator. Exemple : « Quelle douille pour un complexe de 250 mm sur béton ? »",
        "it": "Ciao! Sono l'assistente SFS per il fissaggio di tetti piani (Apertus). Rispondo a domande su fissaggi, "
        "boccole e piastre SFS, solo dalla documentazione SFS e sempre con documento e pagina: ad es. quale boccola e "
        "quale vite per un pacchetto su calcestruzzo, lunghezze e numeri materiale disponibili, preforatura dei pannelli "
        "rigidi o se due prodotti sono compatibili. Prezzi, magazzino e ordini: Webshop SFS; calcolo del vento: Roof "
        "Calculator. Esempio: «Quale boccola per un pacchetto di 250 mm su calcestruzzo?»",
    },
    # "what is apertus / which model are you / wie funktionierst du" (user review: got "which product?")
    "meta_about": {
        "de": "Ich laufe auf Apertus, dem offenen Schweizer Sprachmodell der Swiss AI Initiative (EPFL, ETH Zürich, CSCS). "
        "Apertus formuliert die Antworten, die Fakten kommen nur aus den SFS-Unterlagen: Tabellenwerte direkt aus den "
        "Datenblättern und Katalogen, Textaussagen werden vor der Ausgabe gegen die zitierte Seite geprüft. Wenn etwas "
        "nicht dokumentiert ist, sage ich das, statt zu raten.",
        "en": "I run on Apertus, the open Swiss language model of the Swiss AI Initiative (EPFL, ETH Zurich, CSCS). "
        "Apertus words the answers; the facts come only from the SFS documents: table values straight from the product "
        "sheets and catalogues, text statements checked against the cited page before they are shown. If something is "
        "not documented, I say so instead of guessing.",
        "fr": "Je fonctionne avec Apertus, le modèle de langage ouvert suisse de la Swiss AI Initiative (EPFL, ETH Zurich, "
        "CSCS). Apertus formule les réponses ; les faits proviennent uniquement de la documentation SFS : valeurs des "
        "tableaux directement depuis les fiches produit et catalogues, affirmations vérifiées par rapport à la page citée. "
        "Si une information n'est pas documentée, je le dis au lieu de deviner.",
        "it": "Funziono con Apertus, il modello linguistico aperto svizzero della Swiss AI Initiative (EPFL, ETH Zurigo, "
        "CSCS). Apertus formula le risposte; i fatti provengono solo dalla documentazione SFS: valori delle tabelle "
        "direttamente da schede prodotto e cataloghi, affermazioni verificate rispetto alla pagina citata. Se qualcosa "
        "non è documentato lo dico, invece di indovinare.",
    },
    "meta_memory": {
        "de": "Ich beantworte jede Frage für sich und speichere keinen Gesprächsverlauf. Bitte nennen Sie in jeder Frage "
        "das Produkt (Bezeichnung oder Materialnummer) und, falls relevant, Untergrund und Aufbaudicke.",
        "en": "I answer each question on its own and keep no conversation history. Please include the product (code or "
        "material number) and, where relevant, the substrate and build-up thickness in every question.",
        "fr": "Je réponds à chaque question séparément et ne garde pas d'historique de conversation. Merci d'indiquer dans "
        "chaque question le produit (désignation ou numéro matériel) et, si nécessaire, le support et l'épaisseur du complexe.",
        "it": "Rispondo a ogni domanda separatamente e non conservo la cronologia della conversazione. Indicate in ogni "
        "domanda il prodotto (designazione o numero materiale) e, se serve, il supporto e lo spessore del pacchetto.",
    },
    "meta_thanks": {
        "de": "Gern geschehen! Fragen Sie jederzeit zu SFS Flachdachbefestigung.",
        "en": "You're welcome! Ask me anything about SFS flat-roof fastening.",
        "fr": "Avec plaisir ! N'hésitez pas pour toute question sur la fixation de toitures plates SFS.",
        "it": "Prego! Chiedetemi pure qualsiasi cosa sul fissaggio di tetti piani SFS.",
    },
    "site_conditions": {
        "de": "Zu Wetter- und Arbeitsschutzbedingungen auf der Baustelle enthalten die SFS-Unterlagen keine Angaben. "
        "Bitte die geltenden Arbeitsschutzvorschriften und die Bauleitung bzw. den SFS Anwendungstechnik-Support fragen.",
        "en": "The SFS documents contain no information on weather or site-safety conditions. Please follow the "
        "applicable safety regulations and ask the site management or SFS technical support.",
        "fr": "Les documents SFS ne contiennent aucune information sur les conditions météo ou la sécurité du chantier. "
        "Veuillez suivre les règles de sécurité en vigueur et consulter la direction du chantier ou le support technique SFS.",
        "it": "I documenti SFS non contengono informazioni su condizioni meteo o sicurezza in cantiere. Seguire le "
        "norme di sicurezza vigenti e rivolgersi alla direzione lavori o al supporto tecnico SFS.",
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
    "ask_isoweld_tool": {
        "de": "Meinen Sie das isoweld®-Induktionsschweißgerät oder ein Setzgerät für die Befestiger? Und mit welcher "
        "Stromversorgung (Netz oder Akku)?",
        "en": "Do you mean the isoweld® induction welding device or a setting tool for the fasteners? And which power "
        "supply (mains or battery)?",
        "fr": "Parlez-vous de l'appareil de soudage par induction isoweld® ou d'un outil de pose pour les fixations ? "
        "Et avec quelle alimentation (secteur ou batterie) ?",
        "it": "Intende la saldatrice a induzione isoweld® o un attrezzo di posa per i fissaggi? E con quale "
        "alimentazione (rete o batteria)?",
    },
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
    "ask_use_context": {
        "de": "Wofür bzw. wo möchten Sie es einsetzen (Untergrund, Befestiger bzw. System, Dachaufbau)?",
        "en": "What do you want to use it for (substrate, fastener or system, build-up)?",
        "fr": "Pour quelle application souhaitez-vous l'utiliser (support, fixation ou système, complexe) ?",
        "it": "Per quale applicazione vuole usarlo (supporto, fissaggio o sistema, pacchetto)?",
    },
    "ask_board_deck": {
        "de": "Auf welcher Unterkonstruktion liegt die Platte (Stahltrapezblech, Beton, Holz)? Sie bestimmt den Befestiger.",
        "en": "What deck is the board laid on (steel deck, concrete, timber)? The deck determines the fastener.",
        "fr": "Sur quel support le panneau est-il posé (tôle d'acier, béton, bois) ? C'est lui qui détermine la fixation.",
        "it": "Su quale supporto è posato il pannello (lamiera grecata, calcestruzzo, legno)? È il supporto a determinare il fissaggio.",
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
