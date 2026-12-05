"""Lineage path: "RP45 vs RP50n Unterschied?" -> the documented supersession chain between the two codes.

Loop round 35: refused although the FR Info memos record each step (design change, code change, new version). The
answer walks the supersession table from the older code to the newer one and cites each memo; SQL only.
"""

from __future__ import annotations

from typing import Any

from ..core import codes
from ..core.types import Claim, EvidenceItem, Lang
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .describe import _DIFF

STEP = {
    "de": "{date}: {old} → {new}{what}",
    "en": "{date}: {old} → {new}{what}",
    "fr": "{date} : {old} → {new}{what}",
    "it": "{date}: {old} → {new}{what}",
}
LEAD = {
    "de": "Laut den FR-Info-Rundschreiben ist {b} der Nachfolger von {a}:",
    "en": "According to the FR Info memos, {b} is the successor of {a}:",
    "fr": "Selon les FR Info, {b} succède à {a} :",
    "it": "Secondo le FR Info, {b} è il successore di {a}:",
}
NEW_CODE = {"de": "neuer Produktcode", "en": "new product code", "fr": "nouveau code produit", "it": "nuovo codice prodotto"}


def _edges() -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for r in facts._q("SELECT * FROM supersession WHERE old_key IS NOT NULL AND new_key IS NOT NULL "
                      "ORDER BY effective_date"):
        r = dict(r)
        out.setdefault(r["old_key"], []).append(r)
    return out


def _chain(a: str, b: str, edges: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]] | None:
    """Shortest walk a -> b over supersession edges (each edge used once, at most 5 steps)."""
    frontier: list[tuple[str, list[dict[str, Any]]]] = [(a, [])]
    seen = {a}
    for _ in range(5):
        nxt = []
        for k, path in frontier:
            for e in edges.get(k, []):
                path2 = path + [e]
                if e["new_key"] == b:
                    return path2
                if e["new_key"] not in seen:
                    seen.add(e["new_key"])
                    nxt.append((e["new_key"], path2))
        frontier = nxt
    return None


def lineage_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    if not _DIFF.search(question):
        return None
    res = list({codes.key(r.family or r.key): r for r in pr.resolved}.values())
    if len(res) != 2:
        return None
    edges = _edges()
    ka, kb = (codes.key(r.family or r.key) for r in res)
    path, (a, b) = _chain(ka, kb, edges), (res[0], res[1])
    if not path:
        path, (a, b) = _chain(kb, ka, edges), (res[1], res[0])
    if not path:
        return None
    # same-code rows of a step's codes (design changes of the old code) explain what changed
    keys = {e["old_key"] for e in path} | {e["new_key"] for e in path}
    extra = [dict(r) for r in facts._q(
        f"SELECT * FROM supersession WHERE old_key=new_key AND old_key IN ({','.join('?' * len(keys))}) "
        "AND attribute IS NOT NULL AND old_value IS NOT NULL AND new_value IS NOT NULL ORDER BY effective_date",
        tuple(keys))]
    extra = [e for e in extra if (e.get("old_value") or "").strip() and (e.get("new_value") or "").strip()]
    steps = sorted(path + [e for e in extra if e not in path], key=lambda e: e.get("effective_date") or "")
    d = Draft(route="template", confidence="Hoch")
    d.notes.append("lineage")  # the chain already states the supersession: no extra "replaced by" note
    d.sentences.append(LEAD[lang].format(a=a.surface, b=b.surface))
    for n, e in enumerate(steps, 1):
        src = facts.source_for(e["doc_id"], e.get("page"))
        ev = EvidenceItem(id=f"E{n}", kind="row", source=src,
                          text=f"{e['memo_id']} {e['effective_date']} {e['change_type']} {e['old_code']} -> "
                               f"{e['new_code']} {e.get('attribute') or ''} {e.get('old_value') or ''} -> "
                               f"{e.get('new_value') or ''} | {e.get('quote') or ''}")
        d.evidence.append(ev)
        if e.get("attribute") and e.get("old_value") and e.get("new_value"):
            what = f" ({e['attribute']}: {e['old_value']} → {e['new_value']})"
        elif e["old_key"] != e["new_key"] and e.get("attribute") == "product code":
            what = f" ({NEW_CODE[lang]})"
        else:
            what = ""
        if e["old_key"] == e["new_key"]:  # a design change of one code: "2018-07-12: RP45 (head diameter: 45 → 50)"
            txt = f"{e.get('effective_date') or '–'}: {e['old_code']}{what}"
        else:
            txt = STEP[lang].format(date=e.get("effective_date") or "–", old=e["old_code"], new=e["new_code"], what=what)
        d.sentences.append(f"{txt} ({src.label}).")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
