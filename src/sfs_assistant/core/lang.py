"""Cheap, deterministic language detection for DE/EN/FR/IT questions (short, technical, code-heavy)."""

from __future__ import annotations

import re

from .types import Lang

_MARKERS: dict[Lang, tuple[str, ...]] = {
    "de": (
        "hallo", "servus", "moin", "danke", "dank", "kannst", "du", "dir", "mir", "wer", "bist", "sie", "können", "erinnerst",
        "habt", "ihr", "hab", "lager", "gibts", "noch", "wir", "haben", "man", "oder", "nur", "brauch", "welches", "wieviel", "viele", "edelstahl", "stahl", "aufbau", "dämmung", "teller", "setzen", "geht", "soll", "lieferbar", "auszugswert", "bimsbeton", "porenbeton", "trapezblech", "bestellen", "stück", "im", "vom", "zum", "ein", "dachaufbau", "klemmlänge", "zugelassen",
        "der", "die", "das", "und", "ich", "ist", "welche", "welcher", "welchen", "für", "mit", "nicht", "auf",
        "bei", "kann", "muss", "gibt", "es", "wie", "was", "wo", "bis", "zu", "einer", "einem", "eine", "den",
        "dem", "auch", "sind", "habe", "brauche", "bitte", "unsere", "passt", "tülle", "tüllen", "schraube",
        "befestiger", "holz", "beton", "vorbohren", "länge", "materialnummer", "kostet",
        "dick", "dicke", "tief", "lang", "breit", "zulässig", "geeignet", "verwenden", "schrauben",  # loop round 19
    ),
    "en": (
        "yo", "yoo", "hey", "hi", "hello", "wassup", "sup", "thanks", "thank", "you", "your", "who", "me", "help", "remember", "history", "conversation",
        "into", "ok", "still", "sold", "timber", "deck", "setting", "depth", "cover", "board", "sleeves", "yet", "pieces", "box", "much", "many", "my", "roof", "plate", "need", "it", "this", "there", "any", "lengths",
        "the", "what", "which", "is", "for", "with", "can", "i", "use", "on", "does", "do", "of", "and", "to",
        "how", "where", "are", "in", "available", "difference", "between", "sleeve", "screw", "fastener",
        "wood", "concrete", "price", "length", "exist", "exists",
    ),
    "fr": (
        "salut", "bonjour", "merci", "va", "tu", "vous", "peux", "pouvez", "faire", "qui", "es", "êtes", "aide",
        "en", "dispo", "existe", "quoi", "c'est", "exactement", "rivet", "ça", "combien", "faut", "il", "mon", "ma", "panneau", "toiture", "isolation", "longueur", "plaquette", "pose", "poser", "fixation", "fixations",
        "le", "la", "les", "est", "quelle", "quel", "quels", "pour", "avec", "une", "un", "des", "du", "de",
        "sur", "dans", "peut", "je", "valeur", "d'arrachement", "membrane", "vis", "douille", "béton", "bois",
        "épaisseur", "prix",
        "que", "signifie", "veut", "voulez", "comment",  # "Que signifie CL ?" scored 0 everywhere -> German
    ),
    "it": (
        "ciao", "buongiorno", "grazie", "come", "stai", "sei", "chi", "puoi", "fare", "aiuto",
        "da", "numero", "materiale", "lunghezze", "lunghezza", "quante", "quanti", "scatole", "scatola", "pezzi", "nella", "avete", "magazzino", "devo", "preforare", "supporti", "vale", "dei", "fissaggi", "piastra", "trasparente", "ancora", "c'è", "va", "bene", "tulle", "si", "rovinano", "fiamma", "quando", "saldo", "guaina", "quanto", "costa", "può", "usare", "tassello", "cemento", "lamiera", "spessore",
        "il", "lo", "gli", "è", "qual", "quale", "per", "con", "della", "del", "di", "su", "una", "un", "che",
        "valore", "estrazione", "calcestruzzo", "legno", "vite", "boccola", "prezzo", "posso", "sono",
        "cosa", "significa", "vuol", "dove", "perché",  # "Cosa significa CL?" scored 0 -> German
        "esiste", "esistono", "disponibile", "disponibili", "quali", "anche", "ho", "codice",  # "Esiste RP50x400n?" -> German (loop round 114)
        "serve", "servono", "usa", "alla", "sulla", "questa", "questo",  # "A cosa serve la …?" tied with FR "la"
    ),
}
_DE_COMPOUND = re.compile(r"(?:decke|blech|schalung|dämmung|daemmung|platte|tülle|schraube|aufbau|beton|holz|"
                          r"stärke|dicke|bahn|teller|länge|tiefe|bohrer|werk|ziegel|dielen?|beton)$")
_WORD = re.compile(r"[a-zàâçéèêëîïôûùüÿñæœäöüß']+", re.IGNORECASE)


def detect(text: str, default: Lang = "de") -> Lang:
    words = [w.lower() for w in _WORD.findall(text)]
    if not words:
        return default
    scores: dict[Lang, float] = {lang: 0.0 for lang in _MARKERS}
    for w in words:
        for lang, marks in _MARKERS.items():
            if w in marks:
                scores[lang] += 1.0
    # German construction compounds ("Betondecke", "Holzschalung", "Gefälledämmung"): two markers each
    # (loop round 11: "DT-4,8 in 50 mm Betondecke ok?" scored English on "in" + "ok")
    scores["de"] += sum(2.0 for w in words if len(w) > 6 and _DE_COMPOUND.search(w))
    low = text.lower()
    # capitalised German substrate nouns ("XX in Beton C20/25 ok?" scored English on "in" + "ok", loop round 19)
    scores["de"] += 1.0 * len(re.findall(r"\b(?:Beton|Holz|Stahl|Porenbeton|Bimsbeton|Dämmung|Tülle|Schraube|Ziegel|Glas|Mauerwerk|Blech|Trapezblech|Schalung|Decke|Dach|Platte)\b", text))
    if re.search(r"[äöüß]", low):
        scores["de"] += 1.5
    if re.search(r"[éèêç]|qu'|d'", low):
        scores["fr"] += 1.0
    if re.search(r"\b(è|perché|qual è)\b", low):
        scores["it"] += 1.0
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else default
