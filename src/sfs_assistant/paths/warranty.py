"""Path A: which warranty periods exist for a product, read from the warranty documents' titles.

Why: the 227 warranty PDFs are one template per period with the product name swapped in. Ingest indexes each
identical text once (build_pages.py), so 217 product-specific declarations have no pages and "Garantie RP50n?"
cannot find its own document by text. Which declarations exist IS documented: one file per product and period
("Warranty BS-6,1 (10 years)", "Warranty BS-6,1 (15 years)"). The answer lists those periods and cites the files.

Fires only for a warranty question that names a product with warranty documents and does not ask about
conditions (maritime site, humidity, claims): those need the declaration's text and go to RAG.
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.slots import SLEEVE_WORD
from ..core.types import Claim, EvidenceItem, Lang
from ..retrieval import facts
from ..retrieval.search import _CODE_TOKEN, DOC_INTENT
from .base import Draft

_TITLE = re.compile(r"^Warranty (?P<code>.+?) \((?P<years>\d+) years\)$")
_CONDITIONS = re.compile(
    r"meer|küste|maritim|marine|\bsea\b|coast|\bmer\b|\bmare\b|chlor|feucht|humid|humidit|umidit|säure|acid|acide|acid[oi]|"
    r"korros|corros|bedingung|condition|ausschluss|exclu|claim|reklamation|melden|report|signaler|segnalare|schwimmbad|pool",
    re.I,
)
_ASKED_YEARS = re.compile(r"\b(\d{2})\s*-?\s*(?:jahre?s?|years?|ans|anni)\b|\bWD-(\d{2})\b", re.I)

TEXT = {
    "exist": {
        "de": "Für {code} gibt es Gewährleistungserklärungen über {years} Jahre",
        "en": "For {code} there are limited warranty declarations for {years} years",
        "fr": "Pour {code}, des déclarations de garantie limitée existent pour {years} ans",
        "it": "Per {code} esistono dichiarazioni di garanzia limitata di {years} anni",
    },
    "missing": {
        "de": "eine {n}-Jahres-Erklärung gibt es für {code} nicht",
        "en": "there is no {n}-year declaration for {code}",
        "fr": "il n'existe pas de déclaration sur {n} ans pour {code}",
        "it": "non esiste una dichiarazione di {n} anni per {code}",
    },
    "follows_fastener": {
        "de": "Bei Tüllen und Tellern richtet sich die Garantiedauer nach dem verwendeten Befestiger: "
              "es gilt die Erklärung mit derselben Laufzeit wie für das Befestigungselement",
        "en": "For sleeves and stress plates the period depends on the fastener used: "
              "the declaration with the same period as the fastening element applies",
        "fr": "Pour les douilles et plaquettes, la durée dépend de la fixation utilisée : "
              "on applique la déclaration de même durée que l'élément de fixation",
        "it": "Per tulle e piastre la durata dipende dal fissaggio utilizzato: "
              "si applica la dichiarazione con la stessa durata dell'elemento di fissaggio",
    },
    "yes": {"de": "Ja. ", "en": "Yes. ", "fr": "Oui. ", "it": "Sì. "},
    "and": {"de": "und", "en": "and", "fr": "et", "it": "e"},
}


def _join(items: list[str], lang: Lang) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {TEXT['and'][lang]} {items[-1]}"


# Finds the FR Info statement that sleeve and plate warranties follow the fastener (FR Info 2021_003 p. 2).
# Key words only: the sentence itself is read from the database at runtime, so no SFS text lives in the repo.
_FASTENER_RULE = re.compile(r"[^.]*\bbasis\b[^.]*\bwarrant[^.]*\bfastening element\b[^.]*\.", re.I)


def _warranty_docs() -> list[dict[str, Any]]:
    out = []
    sql = (
        "SELECT d.doc_id, d.title, w.category FROM docs d LEFT JOIN warranty w ON w.doc_id = d.doc_id "
        "WHERE d.family = 'warranty' AND d.role != 'excluded'"
    )
    for d in facts._q(sql):
        m = _TITLE.match(d["title"] or "")
        if m:
            code = m.group("code")
            out.append({"doc_id": d["doc_id"], "title": d["title"], "code": code, "years": int(m.group("years")),
                        "key": codes.key(code), "category": d["category"]})
    return out


def _fastener_rule_page() -> tuple[dict[str, Any], str] | None:
    """The newest memo page saying sleeves and plates get the warranty of the fastener, and that sentence."""
    rows = facts._q(
        "SELECT p.doc_id, p.page_printed, p.page_pdf, p.text FROM pages p JOIN docs d ON d.doc_id = p.doc_id "
        "WHERE d.role = 'memo' AND instr(lower(p.text), 'fastening element') > 0 "
        "AND instr(lower(p.text), 'sleeves') > 0 ORDER BY d.doc_date DESC"
    )
    for r in rows:
        m = _FASTENER_RULE.search(r["text"] or "")
        if m:
            return r, " ".join(m.group(0).split())
    return None


_PLATE = re.compile(r"teller|stress plate|plaquette|piastr|rondell", re.I)
ASK_FASTENER = {
    "sleeve": {"de": "Mit welchem Befestiger wird die Tülle gesetzt?", "en": "Which fastener is the sleeve used with?",
               "fr": "Avec quelle fixation la douille est-elle posée ?", "it": "Con quale fissaggio viene posata la boccola?"},
    "plate": {"de": "Mit welchem Befestiger wird der Teller gesetzt?", "en": "Which fastener is the plate used with?",
              "fr": "Avec quelle fixation la plaquette est-elle posée ?", "it": "Con quale fissaggio viene posata la piastra?"},
}


def _follows_fastener(lang: Lang, kind: str) -> Draft | None:
    found = _fastener_rule_page()
    if not found:
        return None
    page, quote = found
    src = facts.source_for(page["doc_id"], page["page_printed"], page["page_pdf"])
    d = Draft(route="template", confidence="Mittel")
    ev = EvidenceItem(id="E1", kind="page", source=src, text=page["text"])
    d.evidence.append(ev)
    s = TEXT["follows_fastener"][lang]
    d.claims.append(Claim(text=s, evidence_ids=[ev.id], quote=quote))
    d.sentences.append(f"{s} ({src.label}).")
    d.clarifying_question = ASK_FASTENER[kind][lang]
    return d


def warranty_answer(question: str, lang: Lang) -> Draft | None:
    if not DOC_INTENT["warranty"].search(question) or _CONDITIONS.search(question):
        return None
    qkeys = {codes.key(t) for t in _CODE_TOKEN.findall(question) if len(codes.key(t)) >= 3}
    if not qkeys:
        # "Garantie auf isotak Tüllen wie viele Jahre?" (loop round 14): no product, but the sleeve/plate rule applies
        plate = _PLATE.search(question)
        return _follows_fastener(lang, "plate" if plate else "sleeve") if (plate or SLEEVE_WORD.search(question.lower())) else None
    docs = [d for d in _warranty_docs() if d["key"] in qkeys]
    if not docs:
        return None
    asked = {int(a or b) for a, b in _ASKED_YEARS.findall(question)}
    d = Draft(route="template")
    by_code: dict[str, list[dict[str, Any]]] = {}
    for doc in sorted(docs, key=lambda x: x["years"]):
        by_code.setdefault(doc["code"], []).append(doc)
    for code, group in list(by_code.items())[:2]:
        years = sorted({g["years"] for g in group})
        evs = []
        for g in group:
            src = facts.source_for(g["doc_id"], 1)
            ev = EvidenceItem(id=f"E{len(d.evidence) + 1}", kind="row", source=src, text=f"document: {g['title']}",
                              table="docs", row={"doc_id": g["doc_id"], "title": g["title"]})
            d.evidence.append(ev)
            evs.append(ev)
        s = TEXT["exist"][lang].format(code=code, years=_join([str(y) for y in years], lang))
        missing = sorted(n for n in asked if n not in years)
        if missing:
            s += "; " + "; ".join(TEXT["missing"][lang].format(n=n, code=code) for n in missing)
        elif asked and asked <= set(years):
            s = TEXT["yes"][lang] + s
        d.claims.append(Claim(text=s, evidence_ids=[e.id for e in evs], quote=" | ".join(e.text for e in evs)))
        d.sentences.append(f"{s} ({'; '.join(e.source.label for e in evs)}).")
    if any(g["category"] in ("sleeve", "stress plate") for g in docs):
        found = _fastener_rule_page()
        if found:
            page, quote = found
            src = facts.source_for(page["doc_id"], page["page_printed"], page["page_pdf"])
            ev = EvidenceItem(id=f"E{len(d.evidence) + 1}", kind="page", source=src, text=page["text"])
            d.evidence.append(ev)
            s = TEXT["follows_fastener"][lang]
            d.claims.append(Claim(text=s, evidence_ids=[ev.id], quote=quote))
            d.sentences.append(f"{s} ({src.label}).")
    return d
