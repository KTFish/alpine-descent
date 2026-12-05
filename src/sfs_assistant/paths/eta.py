"""ETA-wide questions without a product (SY-120 "Wie lange halten die Befestiger laut ETA?", SY-023 "Su quali supporti
vale l'ETA dei fissaggi?" both asked "which product?"): the current flat-roof ETA states them for all its fasteners.

Read from the newest non-superseded ETA's own sections (2.2-2.7 "Fastening in <substrate>", 2.8 "Working life"), quoted
from the page text, never from memory. Only when the question names the ETA and no product.
"""

from __future__ import annotations

import re

from ..core.types import Claim, EvidenceItem, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft

_ETA = re.compile(r"(?<![A-Za-z])(?:ETA|Zulassung|agrément|benestare)(?![a-z])", re.I)
_LIFE = re.compile(r"wie lange|nutzungsdauer|lebensdauer|haltbar|working life|durab|how long|durée de vie|"
                   r"combien de temps|durata|vita utile|quanto (?:tempo|durano)", re.I)
# a question about WHICH substrates ("Su quali supporti vale l'ETA?"), not any substrate word: "Is there an ETA for the
# deck fasteners?" / "ETA base: which version?" got the substrate list at High (smoke test, 5 Dec)
_SUBS = re.compile(r"(?:welche[nrs]?|which|what|quel(?:le)?s?|qual[ei]|für welche|auf welche[nm]?|su quali|sur quels)\s+"
                   r"(?:\w+\s+){0,1}(?:untergr\w*|substrat\w*|supports?|supporti|unterkonstruktion\w*|"
                   r"tragkonstruktion\w*)", re.I)

LIFE = {
    "de": "Die ETA geht von einer angenommenen Nutzungsdauer von mindestens {y} Jahren aus; das ist keine Garantie des "
          "Herstellers, sondern ein Mittel zur Produktwahl",
    "en": "The ETA is based on an assumed working life of at least {y} years; this is not a guarantee by the producer "
          "but a means for choosing the right products",
    "fr": "L'ETA se base sur une durée d'utilisation présumée d'au moins {y} ans ; ce n'est pas une garantie du fabricant "
          "mais un moyen de choisir les bons produits",
    "it": "L'ETA si basa su una vita utile presunta di almeno {y} anni; non è una garanzia del produttore ma un mezzo "
          "per scegliere i prodotti adatti",
}
SUBS = {
    "de": "Laut ETA sind diese Untergründe geregelt: {lst}; ist der Untergrund unbekannt, wird ein Auszugsversuch vor Ort "
          "empfohlen",
    "en": "Per the ETA, these substrates are covered: {lst}; a site pull-out test is recommended if the substrate's "
          "properties are unknown",
    "fr": "Selon l'ETA, ces supports sont couverts : {lst} ; un essai d'arrachement sur site est recommandé si les "
          "propriétés du support sont inconnues",
    "it": "Secondo l'ETA sono coperti questi supporti: {lst}; se le proprietà del supporto non sono note si raccomanda "
          "una prova di estrazione in cantiere",
}
_SUB_WORDS = {
    "steel sheets": {"de": "Stahlprofiltafeln", "en": "steel sheets", "fr": "tôles d'acier", "it": "lamiera d'acciaio"},
    "aluminium sheets": {"de": "Aluminiumprofiltafeln", "en": "aluminium sheets", "fr": "tôles d'aluminium",
                         "it": "lamiera d'alluminio"},
    "timber constructions": {"de": "Holzkonstruktionen", "en": "timber constructions", "fr": "constructions en bois",
                             "it": "costruzioni in legno"},
    "concrete": {"de": "Beton", "en": "concrete", "fr": "béton", "it": "calcestruzzo"},
    "aerated/light weight concrete": {"de": "Porenbeton/Leichtbeton", "en": "aerated/lightweight concrete",
                                      "fr": "béton cellulaire/léger", "it": "calcestruzzo aerato/leggero"},
    "pumice panel": {"de": "Bimsbetonplatten", "en": "pumice panels", "fr": "panneaux en pierre ponce",
                     "it": "pannelli in pomice"},
}


def _eta_pages() -> list[dict]:
    rows = facts._q("SELECT d.doc_id FROM docs d WHERE d.family='eta' AND d.superseded_by IS NULL "
                    "AND d.title LIKE 'ETA-23/0859%' ORDER BY d.doc_date DESC LIMIT 1")
    if not rows:
        return []
    return [dict(r) for r in facts._q("SELECT doc_id, page_printed AS page, page_pdf, text FROM pages WHERE doc_id=? "
                                      "AND page_pdf <= 4 ORDER BY page_pdf", (rows[0]["doc_id"],))]


def eta_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    if pr.resolved or not _ETA.search(question):
        return None
    life, subs = bool(_LIFE.search(question)), bool(_SUBS.search(question))
    if life == subs:  # neither, or both (ambiguous): leave it to the other paths
        return None
    pages = _eta_pages()
    if not pages:
        return None
    d = Draft(route="template", confidence="Hoch")
    if life:
        for p in pages:
            text = " ".join(p["text"].split())
            m = re.search(r"assumed working life of the component of at least (\d+) years.*?cannot be interpreted as a "
                          r"guarantee", text)
            if m:
                src = facts.source_for(p["doc_id"], p["page"] or p["page_pdf"], p["page_pdf"])
                ev = EvidenceItem(id="E1", kind="page", source=src, text=m.group(0), score=1.0)
                txt = LIFE[lang].format(y=m.group(1))
                d.evidence.append(ev)
                d.sentences.append(f"{txt} ({src.label}).")
                d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
                return d
        return None
    found: list[str] = []
    src = None
    quote = []
    for p in pages:
        text = " ".join(p["text"].split())
        for m in re.finditer(r"2\.[2-7]\.\s*Fastening in ([a-z/ ]+?)\s+Characteristic", text):
            name = m.group(1).strip()
            if name in _SUB_WORDS and name not in found:
                found.append(name)
                quote.append(m.group(0).removesuffix(" Characteristic"))
                src = src or facts.source_for(p["doc_id"], p["page"] or p["page_pdf"], p["page_pdf"])
    if len(found) < 3 or src is None:
        return None
    txt = SUBS[lang].format(lst=", ".join(_SUB_WORDS[n][lang] for n in found))
    test = next((m.group(0) for p in pages for m in [re.search(
        r"A site pull-?\s?out test is recommended if the properties of the [a-z ]+? are unknown", " ".join(p["text"].split()))]
        if m), None)
    if test is None:
        return None
    # verbatim spans of the page text: the section headings found, and the pull-out test sentence
    ev = EvidenceItem(id="E1", kind="page", source=src, score=1.0, text=" | ".join(quote) + " | " + test)
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
