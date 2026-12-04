"""Cheap, deterministic language detection for DE/EN/FR/IT questions (short, technical, code-heavy)."""

from __future__ import annotations

import re

from .types import Lang

_MARKERS: dict[Lang, tuple[str, ...]] = {
    "de": (
        "der", "die", "das", "und", "ich", "ist", "welche", "welcher", "welchen", "für", "mit", "nicht", "auf",
        "bei", "kann", "muss", "gibt", "es", "wie", "was", "wo", "bis", "zu", "einer", "einem", "eine", "den",
        "dem", "auch", "sind", "habe", "brauche", "bitte", "unsere", "passt", "tülle", "tüllen", "schraube",
        "befestiger", "holz", "beton", "vorbohren", "länge", "materialnummer", "kostet",
    ),
    "en": (
        "the", "what", "which", "is", "for", "with", "can", "i", "use", "on", "does", "do", "of", "and", "to",
        "how", "where", "are", "in", "available", "difference", "between", "sleeve", "screw", "fastener",
        "wood", "concrete", "price", "length",
    ),
    "fr": (
        "le", "la", "les", "est", "quelle", "quel", "quels", "pour", "avec", "une", "un", "des", "du", "de",
        "sur", "dans", "peut", "je", "valeur", "d'arrachement", "membrane", "vis", "douille", "béton", "bois",
        "épaisseur", "prix",
    ),
    "it": (
        "il", "lo", "gli", "è", "qual", "quale", "per", "con", "della", "del", "di", "su", "una", "un", "che",
        "valore", "estrazione", "calcestruzzo", "legno", "vite", "boccola", "prezzo", "posso", "sono",
    ),
}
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
    low = text.lower()
    if re.search(r"[äöüß]", low):
        scores["de"] += 1.5
    if re.search(r"[éèêç]|qu'|d'|l'", low):
        scores["fr"] += 1.0
    if re.search(r"\b(è|perché|qual è)\b", low):
        scores["it"] += 1.0
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else default
