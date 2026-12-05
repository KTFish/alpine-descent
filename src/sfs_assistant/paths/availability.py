"""Path A: "is X still available?" answered from the supersession table (FR Info product changes).

Why: in C6, 7 answerable "gibt's die noch? / still sold? / c'è ancora?" questions ended as "not documented".
The FR Info memo was among the 8 retrieved pages, but the 8B writer said "not answerable". Every one of those
products has a curated supersession row (replace / prune / rename) with date, memo page and a checked quote,
so the answer is read from the row and no model writes facts.

Fires only when
- the question asks about availability (DE/EN/FR/IT phrases below) and a replace / prune row exists for a
  product in it, or
- the question names an old product name that was renamed (e.g. "SPIKE twister"), with or without such a phrase.
Rows where the code stays the same (spec changes such as AJ-M6 -> AJ-M6) are ignored.
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.types import Claim, EvidenceItem, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft

AVAILABILITY = re.compile(
    r"(gibt\W?s\b.{0,40}\bnoch|gibt es\b.{0,40}\bnoch|"
    r"noch (?:lieferbar|erhältlich|verfügbar|im sortiment|im programm|zu haben|bestellbar|zu bekommen|angeboten)|"
    r"noch bestell\w*|bestell\w* möglich|noch (?:verwenden|nehmen|einsetzen|benutzen|verbauen)|still use|"
    r"encore utiliser|ancora usare|"
    # "Was ist der Nachfolger der R45?" / "Welche Tülle ersetzt die RP45x100?" (loop round 82 refused / asked back)
    r"nachfolge\w*|ersetzt (?:die|den|das)\b|successor|replaces (?:the )?\w|successeur|remplace (?:la|le|les)\b|"
    r"successore|sostituisce|nicht mehr (?:lieferbar|erhältlich|verfügbar|im)|"
    # "What is the newest replacement for the IG-6,0?" flipped on the writer (fresh v3 FW-19)
    # the product code right after it: "replacement for a broken IF240 battery" is a spare part, not a successor
    r"replacement (?:for|of) (?:the )?(?-i:[A-Z]{2})|ersatz (?:für|der|des|von) (?:die |den |das )?(?-i:[A-Z]{2})|"
    r"remplaçant (?:de |du |des )?(?:la |le |l')?(?-i:[A-Z]{2})|sostituto (?:del|della|di) (?:la )?(?-i:[A-Z]{2})|"
    r"ausgelaufen|still (?:available|sold|offered|in the range|on offer|made|produced|supplied|exist)|"
    r"can (?:i|we|you) still (?:order|buy|get)|discontinued|no longer (?:available|sold|offered)|"
    r"toujours (?:disponible|vendu|proposé|au catalogue|fabriqué)|"
    r"encore (?:disponible|vendu|en vente|au catalogue|fabriqué)|"
    r"(?:peut-on|on peut) encore (?:commander|acheter)|n'est plus (?:disponible|vendu|proposé)|"
    r"c'è ancora|ci sono ancora|si trova ancora|ancora (?:disponibile|in vendita|a catalogo|prodott\w)|"
    r"si può ancora (?:ordinare|comprare)|fuori produzione|non (?:è )?più (?:disponibile|in vendita)|"
    # "RP50 x 120n ist das noch aktuell oder ersetzt?" (loop round 14: RAG wrote "im aktuellen Angebot" + 8 pages)
    r"noch aktuell|\boder ersetzt|abgelöst|still current|been replaced|superseded|obsolete|"
    r"toujours d'actualité|(?:été|est) remplacé|ancora attuale|(?:stato|è) sostituit)",
    re.I,
)

_SUCCESSOR = re.compile(r"nachfolge|ersetzt|successor|replaces|replacement|ersatz|successeur|remplace|successore|sostitu", re.I)
_TYPES = ("replace", "prune", "rename", "code_change")  # code_change: a new code, worded as a rename (round 81: RP45)

TEXT = {
    "replace": {
        "de": "Nein. {old} wird nicht mehr angeboten; Ersatz ist {new} (seit {date})",
        "en": "No. {old} is no longer offered; it was replaced by {new} (from {date})",
        "fr": "Non. {old} n'est plus proposé ; il est remplacé par {new} (depuis le {date})",
        "it": "No. {old} non è più offerto; è stato sostituito da {new} (dal {date})",
    },
    # marked in a product sheet ("*Discontinued, availability depending on stock"), no memo and no date
    "replace_sheet": {
        "de": "{old} ist laut Produktdatenblatt ausgelaufen (Verfügbarkeit je nach Lagerbestand); Nachfolger: {new}",
        "en": "{old} is marked as discontinued in the product sheet (availability depending on stock); successor: {new}",
        "fr": "{old} est indiqué comme abandonné dans la fiche produit (disponibilité selon stock) ; successeur : {new}",
        "it": "{old} è indicato come fuori produzione nella scheda prodotto (disponibilità secondo scorte); "
              "successore: {new}",
    },
    "prune": {
        "de": "Nein. {old} wurde aus dem Sortiment gestrichen (seit {date})",
        "en": "No. {old} was discontinued (from {date})",
        "fr": "Non. {old} a été retiré de la gamme (depuis le {date})",
        "it": "No. {old} è stato eliminato dalla gamma (dal {date})",
    },
    "rename": {
        "de": "{old} ist die alte Bezeichnung; seit {date} heißt das Produkt {new}",
        "en": "{old} is the old name; since {date} the product is called {new}",
        "fr": "{old} est l'ancienne désignation ; depuis le {date}, le produit s'appelle {new}",
        "it": "{old} è la vecchia denominazione; dal {date} il prodotto si chiama {new}",
    },
}


LISTED = {
    "de": "{p} ist im {doc} aufgeführt (Art.-Nr. {a}); eine Ablösung oder Streichung ist in den Produktänderungs-Infos "
          "nicht dokumentiert",
    "en": "{p} is listed in the {doc} (art. no. {a}); no replacement or discontinuation is documented in the product "
          "change notices",
    "fr": "{p} figure dans le {doc} (n° art. {a}) ; aucun remplacement ni retrait n'est documenté dans les infos de "
          "modification produit",
    "it": "{p} è elencato nel {doc} (n. art. {a}); nessuna sostituzione o eliminazione è documentata nelle note di "
          "modifica prodotto",
}


def _listed(pr: PremiseResult, lang: Lang) -> Draft | None:
    """Asked "still current?" and no change row: say where the exact code is listed, newest catalogue first.

    Confidence Mittel: a missing change row is not proof that nothing changed."""
    exact = [r for r in pr.resolved if r.exists]
    if len(exact) != 1:
        return None
    r = exact[0]
    rows = [dict(x) for x in facts._q(
        "SELECT a.*, d.doc_date FROM cat_article a JOIN docs d ON d.doc_id=a.doc_id "
        "WHERE a.code_key IN (?, ?) AND a.art_no IS NOT NULL ORDER BY a.catalogue = ? DESC, d.doc_date DESC, a.page",
        (r.key, codes.strip_n(r.key), "it" if lang == "it" else "de"))]  # article numbers differ per national catalogue
    if not rows:
        return None
    a = rows[0]
    src = facts.source_for(a["doc_id"], a.get("page"), a.get("page_pdf"))
    doc = facts.doc_meta(a["doc_id"]).get("title") or src.label
    ev_text = f"{a['product_code']} | art. no. {a['art_no']} | {doc}"
    ev = EvidenceItem(id="E1", kind="row", source=src, text=ev_text, table="cat_article", row=a)
    s = LISTED[lang].format(p=a["product_code"], doc=doc, a=a["art_no"])
    d = Draft(route="template", confidence="Mittel")
    d.evidence.append(ev)
    d.claims.append(Claim(text=s, evidence_ids=[ev.id], quote=ev_text))
    d.sentences.append(f"{s} ({src.label}).")
    d.notes.append("availability")
    return d


def asks_availability(question: str) -> bool:
    return bool(AVAILABILITY.search(question))


def _date(iso: str | None) -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    return f"{m.group(3)}.{m.group(2)}.{m.group(1)}" if m else (iso or "")


def _usable(row: dict[str, Any]) -> bool:
    if row.get("change_type") not in _TYPES or not row.get("old_code") or not row.get("doc_id"):
        return False
    if row["change_type"] in ("replace", "rename") and not row.get("new_code"):
        return False
    new = row.get("new_code") or ""
    return not (new and codes.key(row["old_code"]) == codes.key(new))  # same code: a spec change, not availability


def _current(key: str) -> bool:
    """A code or family listed in a product sheet's range table or a catalogue article table."""
    k2 = codes.strip_n(key)
    return bool(facts._q(
        "SELECT 1 FROM product_range WHERE code_key IN (?,?) OR family_key IN (?,?) UNION ALL "
        "SELECT 1 FROM cat_article WHERE code_key IN (?,?) OR family_key IN (?,?) LIMIT 1", (key, k2) * 4))


def _name_matches(question: str) -> list[tuple[dict[str, Any], bool]]:
    """Rows whose old name appears in the question but is not a code we resolve (IF80 -> IF80-S/-L, SPIKE twister).

    Returns (row, exact): exact = the whole old name appears in the question; otherwise a code token in the question
    is a prefix of the old code (IF80 for IF80-S).
    """
    qn = " " + re.sub(r"\s+", " ", question.lower()) + " "
    code_like = re.findall(r"[A-Za-z][A-Za-z0-9\-,\.]*\d[A-Za-z0-9\-,\.]*", question)
    qtokens = [t for t in code_like if len(codes.key(t)) >= 4]
    out = []
    for row in facts.supersession_all():
        if not _usable(row):
            continue
        pieces = [p.strip() for p in re.split(r"/|\(", row["old_code"]) if p.strip(" )")]
        for p in pieces:
            p = p.strip(" )")
            if len(p) < 4:
                continue
            if re.search(r"(?<![\w-])" + re.escape(p.lower()) + r"(?![\w-])", qn):
                out.append((row, True))
                break
            kp = codes.key(p)
            # prefix only for a token that is not itself a current product ("IF80" -> IF80-S); "FI-P-6,8 still
            # available?" must not hit a discontinued "FI-P-6,8-<variant>" row
            if any(kp.startswith(codes.key(t)) and kp != codes.key(t) and not _current(codes.key(t)) for t in qtokens):
                out.append((row, False))
                break
    return out


def availability_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    intent = asks_availability(question)
    rows: list[dict[str, Any]] = []
    if intent:
        rows += [r for r in pr.supersessions if _usable(r)]
    for row, exact in _name_matches(question):
        if intent or (exact and row["change_type"] == "rename"):
            rows.append(row)
    seen: set[Any] = set()
    uniq = []
    for r in sorted(rows, key=lambda r: r.get("effective_date") or "", reverse=True):
        k = (r["old_code"], r.get("new_code"), r["change_type"])
        if r["id"] in seen or k in seen:
            continue
        seen.update({r["id"], k})
        uniq.append(r)
    if not uniq:
        # no change row: say nothing. "Listed, no change documented" was wrong when the change table missed a memo
        # (C17 SY-041: a discontinued plate); _listed() is kept for when the table is complete
        return None
    # one sentence per memo + change + date + successor: "IF80-S / IF80-L was discontinued"
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for r in uniq:
        key = (r["doc_id"], r.get("page"), r["change_type"], r.get("effective_date"), r.get("new_code") or "")
        groups.setdefault(key, []).append(r)
    d = Draft(route="template")
    for i, grp in enumerate(list(groups.values())[:3], 1):
        r = grp[0]
        old = " / ".join(dict.fromkeys(x["old_code"] for x in grp))
        date = _date(r.get("effective_date"))
        src = facts.source_for(r["doc_id"], r.get("page"))
        new = r.get("new_code") or ""
        ev_text = f"{old} | {r['change_type']} | {new} | {date} | \"{r.get('quote') or ''}\""
        ev = EvidenceItem(id=f"E{i}", kind="row", source=src, text=ev_text, table="supersession", row=r)
        kind = "replace_sheet" if r["change_type"] == "replace" and not r.get("memo_id") else r["change_type"]
        kind = "rename" if kind == "code_change" else kind
        s = TEXT[kind][lang].format(old=old, new=new, date=date)
        if _SUCCESSOR.search(question):
            # "What is the successor of X?" is not a yes/no question: no leading "No."
            s = s.split(". ", 1)[1] if s.startswith(("Nein. ", "No. ", "Non. ")) else s
        d.evidence.append(ev)
        d.claims.append(Claim(text=s, evidence_ids=[ev.id], quote=ev_text))
        d.sentences.append(f"{s} ({src.label}).")
    d.notes.append("availability")  # the pipeline skips the generic supersession note: this answer already says it
    return d
