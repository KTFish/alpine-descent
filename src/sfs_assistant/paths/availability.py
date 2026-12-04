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
    r"noch bestell\w*|bestell\w* möglich|nicht mehr (?:lieferbar|erhältlich|verfügbar|im)|"
    r"ausgelaufen|still (?:available|sold|offered|in the range|on offer|made|produced|supplied|exist)|"
    r"can (?:i|we|you) still (?:order|buy|get)|discontinued|no longer (?:available|sold|offered)|"
    r"toujours (?:disponible|vendu|proposé|au catalogue|fabriqué)|"
    r"encore (?:disponible|vendu|en vente|au catalogue|fabriqué)|"
    r"(?:peut-on|on peut) encore (?:commander|acheter)|n'est plus (?:disponible|vendu|proposé)|"
    r"c'è ancora|ci sono ancora|si trova ancora|ancora (?:disponibile|in vendita|a catalogo|prodott\w)|"
    r"si può ancora (?:ordinare|comprare)|fuori produzione|non (?:è )?più (?:disponibile|in vendita))",
    re.I,
)

_TYPES = ("replace", "prune", "rename")

TEXT = {
    "replace": {
        "de": "Nein. {old} wird nicht mehr angeboten; Ersatz ist {new} (seit {date})",
        "en": "No. {old} is no longer offered; it was replaced by {new} (from {date})",
        "fr": "Non. {old} n'est plus proposé ; il est remplacé par {new} (depuis le {date})",
        "it": "No. {old} non è più offerto; è stato sostituito da {new} (dal {date})",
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
            if any(kp.startswith(codes.key(t)) and kp != codes.key(t) for t in qtokens):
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
        s = TEXT[r["change_type"]][lang].format(old=old, new=new, date=date)
        d.evidence.append(ev)
        d.claims.append(Claim(text=s, evidence_ids=[ev.id], quote=ev_text))
        d.sentences.append(f"{s} ({src.label}).")
    d.notes.append("availability")  # the pipeline skips the generic supersession note: this answer already says it
    return d
