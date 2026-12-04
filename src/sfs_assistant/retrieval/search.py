"""Hybrid page retrieval: entity-first filter + BM25 (question terms and English rewrite) + optional dense,
fused with reciprocal rank fusion, then a doc-role prior and newest-wins demotion of superseded documents.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Any

from ..config import FLAGS
from ..core import codes
from ..core.types import EvidenceItem
from . import facts

log = logging.getLogger(__name__)

ROLE_PRIOR = {"core": 1.0, "memo": 0.9, "cert": 0.75, "attachment": 0.6, "manual": 0.55, "warranty": 0.5, "low": 0.35}
_STOP = set(
    ["der", "die", "das", "und", "ich", "ist", "welche", "welcher", "welchen", "für", "mit", "nicht", "auf", "bei", "kann", "muss", "gibt", "es", "wie", "was", "wo", "bis", "zu", "einer", "einem", "eine", "den", "dem", "auch", "sind", "habe", "brauche", "bitte", "unsere", "unser", "mir", "mich", "man", "the", "what", "which", "is", "for", "with", "can", "use", "on", "does", "do", "of", "and", "to", "how", "where", "are", "in", "a", "an", "it", "this", "that", "le", "la", "les", "est", "quelle", "quel", "pour", "avec", "une", "un", "des", "du", "de", "sur", "dans", "peut", "je", "il", "lo", "gli", "qual", "quale", "per", "con", "della", "del", "di", "su", "che", "sono", "posso", "ein", "einen", "oder", "or", "ou", "o"]
)
_WORD = re.compile(r"[\wäöüßàâçéèêëîïôûùÿñ]{3,}", re.IGNORECASE)


def _terms(text: str) -> list[str]:
    out = []
    for w in _WORD.findall(text.lower()):
        if w in _STOP or w.isdigit():
            continue
        out.append(w)
    return list(dict.fromkeys(out))


def _alias_terms(terms: list[str]) -> list[str]:
    extra: list[str] = []
    for t in terms:
        for r in facts._q("SELECT canon FROM aliases WHERE lower(term)=?", (t,)):
            extra += _terms(r["canon"])
    return extra


def _fts(terms: list[str], limit: int = 40, where: str = "", args: tuple[Any, ...] = ()) -> list[int]:
    if not terms:
        return []
    q = " OR ".join(f'"{t}"' for t in terms[:24])
    sql = (
        "SELECT p.page_uid FROM pages_fts f JOIN pages p ON p.page_uid=f.rowid "
        f"WHERE pages_fts MATCH ? {where} ORDER BY bm25(pages_fts, 2.0, 1.0, 0.5) LIMIT ?"
    )
    try:
        return [r["page_uid"] for r in facts.db().execute(sql, (q, *args, limit))]
    except Exception as exc:
        log.warning("fts failed: %s", exc)
        return []


def _entity_pages(keys: list[str], limit: int = 30) -> list[int]:
    """Pages mentioning a resolved code. The product's OWN documents (sheet, DoP...) come first, then core/memo
    pages, then everything else; within a group the catalogue/sheet order is kept by page number."""
    if not keys:
        return []
    conds = " OR ".join(["(' ' || codes || ' ') LIKE ?"] * len(keys))
    args = tuple(f"% {k}%" for k in keys)
    rows = facts._q(
        f"SELECT p.page_uid, p.page_pdf, p.n_chars, d.title, d.role FROM pages p JOIN docs d ON d.doc_id=p.doc_id "
        f"WHERE ({conds}) LIMIT 400",
        args,
    )
    fams = {codes.split(k)[0] or k for k in keys}

    def own(title: str | None) -> bool:
        tk = codes.key(title or "")
        return any(f and f in tk for f in fams)

    role_rank = {"core": 1, "memo": 2}
    rows.sort(key=lambda r: (0 if own(r["title"]) and r["role"] == "core" else role_rank.get(r["role"], 3), r["page_pdf"]))
    return [r["page_uid"] for r in rows[:limit]]


def _dense(query: str, limit: int = 40) -> list[int]:
    try:
        from . import dense  # optional module (bge-m3); absent until vectors are built
    except Exception:
        return []
    try:
        return dense.search(query, limit)
    except Exception as exc:
        log.warning("dense failed: %s", exc)
        return []


def _page_item(uid: int, eid: str, score: float) -> EvidenceItem | None:
    rows = facts._q(
        "SELECT p.*, d.role, d.superseded_by FROM pages p JOIN docs d ON d.doc_id=p.doc_id WHERE p.page_uid=?",
        (uid,),
    )
    if not rows:
        return None
    r = rows[0]
    src = facts.source_for(r["doc_id"], r["page_printed"], r["page_pdf"])
    note = f"superseded by {r['superseded_by']}" if r["superseded_by"] else None
    return EvidenceItem(
        id=eid, kind="page", source=src, text=f"[{r['header']}]\n{r['text']}", score=score, superseded_note=note
    )


def search(
    question: str, en_query: str | None, resolved: list[codes.Resolved], k: int = 8
) -> tuple[list[EvidenceItem], dict[str, Any]]:
    lists: dict[str, list[int]] = {}
    keys = []
    for r in resolved:
        keys.append(r.key if r.exists else (r.family or r.key))
    lists["entity"] = _entity_pages(list(dict.fromkeys(keys)))
    q_terms = _terms(question)
    lists["bm25_q"] = _fts(q_terms + _alias_terms(q_terms))
    if en_query and FLAGS.use_en_rewrite:
        lists["bm25_en"] = _fts(_terms(en_query))
    if FLAGS.use_dense:
        lists["dense"] = _dense(en_query or question)
    weights = {"entity": 3.0, "bm25_q": 1.0, "bm25_en": 1.0, "dense": 1.0}
    fused: dict[int, float] = defaultdict(float)
    for name, uids in lists.items():
        for rank, uid in enumerate(uids):
            fused[uid] += weights.get(name, 1.0) / (60 + rank)
    # role prior + superseded demotion
    scored: list[tuple[float, int]] = []
    if fused:
        meta = {
            r["page_uid"]: r
            for r in facts._q(
                f"SELECT p.page_uid, d.role, d.superseded_by FROM pages p JOIN docs d ON d.doc_id=p.doc_id "
                f"WHERE p.page_uid IN ({','.join('?' * len(fused))})",
                tuple(fused),
            )
        }
        for uid, s in fused.items():
            m = meta.get(uid)
            if m is None:
                continue
            prior = ROLE_PRIOR.get(m["role"], 0.4)
            if m["superseded_by"]:
                prior *= 0.3
            scored.append((s * prior, uid))
    scored.sort(reverse=True)
    pool = scored[: max(k * 3, 20)]
    if FLAGS.use_reranker:
        try:
            from . import rerank  # optional (bge-reranker-v2-m3 service)

            pool = rerank.rerank(en_query or question, pool, k * 2)
        except Exception:
            pass
    items: list[EvidenceItem] = []
    for s, uid in pool[:k]:
        it = _page_item(uid, f"P{len(items) + 1}", s)
        if it:
            items.append(it)
    info = {name: len(v) for name, v in lists.items()}
    return items, info
