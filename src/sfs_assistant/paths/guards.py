"""Shared guards for the deterministic paths (they skip the LLM support check, so a wrong trigger is a confident FP).

Loop round 11 (adversarial prompts against the new paths):
- "Hilti HUS 6 statt DT-4,8 in Beton ok?" got the DT-4,8 application row (the question is about a competitor swap)
- "welche bits hat Würth für TIA?" got the SFS bits of the TIA sheet
"""

from __future__ import annotations

import re

# another brand, or a substitution ("instead of"): the question is not about the SFS product's own documented data
FOREIGN = re.compile(
    r"\bstatt\b|anstelle|instead|au lieu|invece|al posto|"
    r"hilti|würth|wuerth|rawl|ejot|fischer|\bspit\b|etanco|faynot|berner|bostik|soprema|bauder|sika\b|"
    r"fremd(?:produkt|hersteller|fabrikat)|other brand|another brand|autre marque|altra marca|competitor|konkurren",
    re.I,
)


def foreign(question: str) -> bool:
    return bool(FOREIGN.search(question))


# another manufacturer named (not a substitution word, not Sika: SFS makes the Sarnafast private label for Sika).
# "Darf ich Hilti-Schrauben mit RP50n-Tüllen kombinieren?" asked "which product?" (fresh questions, 5 Dec)
BRAND = re.compile(
    # fastener makers only: a membrane or insulation maker (Bauder, Soprema, Bostik, Rockwool) names the build-up,
    # not a combination ("Schraube für Bauder PIR Dämmung 140 mm auf Beton?" was refused, probe 5 Dec)
    r"hilti|würth|wuerth|rawl|ejot|fischer|(?<![a-z])spit(?![a-z])|etanco|faynot|berner|"
    r"fremd(?:produkt|hersteller|fabrikat)|other brand|another brand|autre marque|altra marca|competitor|konkurren",
    re.I,
)
