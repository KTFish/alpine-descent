"""Hybrid page retrieval: entity-first filter + BM25 (question terms and English rewrite) + optional dense,
fused with reciprocal rank fusion, then a doc-role prior and newest-wins demotion of superseded documents.
"""

from __future__ import annotations

import json
import time
import logging
import os
import re
import urllib.request
from collections import defaultdict
from pathlib import PurePosixPath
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

# Questions ABOUT an approval, a declaration of performance or a warranty need those documents, which ROLE_PRIOR
# otherwise ranks below product sheets (cert 0.75, warranty 0.5). C6: 11 of 14 "document not retrieved" misses
# were ETA / DoP / warranty questions. Doc families come from ingest/doc_rules.py.
DOC_INTENT = {
    "eta": re.compile(r"\beta\b|\beta[-\s/]?\d|\bzulassung|agrément technique|benestare tecnico", re.I),
    "dop": re.compile(
        r"\bdops?\b|leistungserkl[äa]rung|declarations? of performance|déclarations? des? performances?|"
        r"dichiarazion[ei] d[ie]i? prestazion[ei]",
        re.I,
    ),
    "warranty": re.compile(r"\bgarantie\b|garantiezeit|garantiedauer|warrant|garanzi|gewährleistung", re.I),
}


def doc_intent(text: str) -> list[str]:
    """Document families the question explicitly asks about (eta, dop, warranty)."""
    return [fam for fam, rx in DOC_INTENT.items() if rx.search(text)]


_CODE_TOKEN = re.compile(r"\b[A-Za-z]{1,6}(?:-[A-Za-z]{1,4})*-?\d+(?:[,.]\d+)?[A-Za-z]?\b")


def _title_pages(question: str, families: list[str]) -> list[int]:
    """Pages of documents of `families` whose TITLE names a product code from the question.

    "Garantie BS-S-4,8 20 Jahre?" -> "Warranty BS-S-4,8 (20 years)". Keyword search cannot do this ("BS-S-4,8"
    splits into fragments shorter than 3 characters), and the entity list is cut at 30 pages before it.
    """
    keys = {codes.key(t) for t in _CODE_TOKEN.findall(question) if len(codes.key(t)) >= 3}
    if not keys:
        return []
    docs = facts._q(
        f"SELECT doc_id, title FROM docs WHERE family IN ({','.join('?' * len(families))}) AND role != 'excluded'",
        tuple(families),
    )
    ids = [d["doc_id"] for d in docs if keys & {codes.key(t) for t in _CODE_TOKEN.findall(d["title"] or "")}]
    if not ids:
        return []
    return [r["page_uid"] for r in facts._q(
        f"SELECT page_uid FROM pages WHERE doc_id IN ({','.join('?' * len(ids))}) ORDER BY doc_id, page_pdf LIMIT 20", tuple(ids))]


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


# question intent -> section names of a product sheet (sections are stored per page at ingestion)
_SECTION_INTENT = (
    (re.compile(r"drehzahl|rpm|u/min|tr/min|giri|gerät|werkzeug|setzger|install|montage|verarbeit|\bpose\b|posa|"
                r"\bbits?\b|bohrer|drill|outil|attrezz|tool|embout|inserto", re.I),
     ("installation", "tools")),
    (re.compile(r"kombinier|combin|passt|zusammen|compatib|abbinab", re.I), ("combine",)),
)
# what the product is for / which surface: the intro on page 1 of its own sheet ("La piastra IF/IG-C-82x40 è per
# supporti rigidi?" cited the DT-4,8 combination tables instead, C46 SY-138)
_APPLICATION = re.compile(r"untergr|substrat|support|surface|oberfl|geeignet|suitab|adatt|rigid|starr|"
                          r"weich|(?<![a-z])soft(?![a-z])|einsatz|anwendung|applica|wofür|what (?:is|are) .{0,30}for", re.I)


_MATNO = re.compile(r"material\s?n|materialnum|numero (?:di )?materiale|num[ée]ro (?:de )?mat|n° mat|art\.?-?nr|artikeln|article n", re.I)


def _section_pins(text: str, keys: list[str], limit: int = 2) -> list[int]:
    """Pages of the named product's OWN product sheet whose section matches the question's intent."""
    if not keys:
        return []
    wanted = [secs for rx, secs in _SECTION_INTENT if rx.search(text)]
    if len(set(keys)) >= 2:
        wanted.append(("combine",))  # two named products: whether they go together is on their sheets
    first = len(set(keys)) == 1 and bool(_APPLICATION.search(text))
    if first and _MATNO.search(text):
        wanted.append(("product range",))  # "… per supporti rigidi? numero materiale?": both halves
    if not wanted and not first:
        return []
    fams = {codes.split(k)[0] or k for k in keys} | set(keys)  # plates: "IFIGC82X40" is the sheet's whole name
    rows = facts._q(
        "SELECT p.page_uid, p.section, p.page_pdf, d.title FROM pages p JOIN docs d ON d.doc_id=p.doc_id "
        "WHERE d.role='core' AND d.title LIKE 'Product Sheet%' AND d.title NOT LIKE '%Sarnafast%' ORDER BY p.page_pdf"
    )
    out: list[int] = []
    for r in rows:
        name = (r["title"] or "").replace("Product Sheet", "")
        # "<A> / <B>" sheets, and "IF/IG-C-82×40" whose own name has a slash
        tks = [codes.key(x) for x in name.split(" / ")] + [codes.key(x) for x in name.split("/")]
        if not any(f and tk.startswith(f) and (len(tk) == len(f) or not tk[len(f)].isalnum()) for f in fams for tk in tks):
            continue
        sec = (r["section"] or "").lower()
        if any(any(s in sec for s in secs) for secs in wanted) or (first and r["page_pdf"] == 1):
            out.append(r["page_uid"])
    return out[:limit]


HYBRID_URL = os.getenv("SFS_HYBRID_RETRIEVE_URL", "http://127.0.0.1:8201/retrieve")
HYBRID_TIMEOUT_S = float(os.getenv("SFS_HYBRID_RETRIEVE_TIMEOUT_S", "3"))
_by_file: dict[str, list[str]] | None = None


_hybrid_down_until = 0.0


def _hybrid_pages(question: str) -> list[int]:
    """The hybrid retriever's ranked (file, physical page) hits mapped onto our page_uids.

    [] when its service is down, slow or
    finds nothing: the other lists carry on alone."""
    global _by_file, _hybrid_down_until
    if time.monotonic() < _hybrid_down_until:  # failed recently: do not wait on a dead tunnel for every question
        return []
    try:
        body = json.dumps({"question": question}).encode("utf-8")
        req = urllib.request.Request(HYBRID_URL, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=HYBRID_TIMEOUT_S) as r:
            hits = json.loads(r.read().decode("utf-8")).get("hits") or []
    except Exception as exc:  # noqa: BLE001
        log.info("hybrid retriever unavailable: %s", exc)
        _hybrid_down_until = time.monotonic() + 60.0
        return []
    if _by_file is None:
        _by_file = defaultdict(list)
        for d in facts._q("SELECT doc_id, path FROM docs WHERE path IS NOT NULL"):
            _by_file[PurePosixPath(d["path"].replace("\\", "/")).name.lower()].append(d["doc_id"])
    out: list[int] = []
    for h in hits:
        docs = _by_file.get(PurePosixPath(str(h.get("path") or "")).name.lower())
        if not docs or h.get("page") is None:
            continue
        for r in facts._q(
            f"SELECT page_uid FROM pages WHERE page_pdf=? AND doc_id IN ({','.join('?' * len(docs))})",
            (h["page"], *docs),
        ):
            if r["page_uid"] not in out:
                out.append(r["page_uid"])
    return out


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
    if FLAGS.hybrid_retriever:
        lists["hybrid70b"] = _hybrid_pages(question)
    # only with a named product: "Su quali supporti vale l'ETA?" / "how fast to report a warranty claim?" (no product)
    # then pulled one product's ETA or warranty and got answered from it, incompletely (C11: 2 FPs)
    intent = doc_intent(question + " " + (en_query or "")) if FLAGS.doc_intent and resolved else []
    if intent:
        # the asked-for document type: its pages naming the product first, then keyword search inside that type
        in_fam = f"SELECT doc_id FROM docs WHERE family IN ({','.join('?' * len(intent))})"
        fam_uids = {
            r["page_uid"]
            for r in facts._q(
                f"SELECT page_uid FROM pages WHERE doc_id IN ({in_fam}) "
                f"AND page_uid IN ({','.join('?' * len(lists['entity'])) or 'NULL'})",
                (*intent, *lists["entity"]),
            )
        }
        own = list(dict.fromkeys(_title_pages(question, intent) + [u for u in lists["entity"] if u in fam_uids]))
        terms = list(dict.fromkeys(q_terms + _alias_terms(q_terms) + (_terms(en_query) if en_query else [])))
        # FR Info memos too: product-wide statements ("DoPs exist per product, not per combination") live there
        memo_too = f"AND p.doc_id IN ({in_fam} UNION SELECT doc_id FROM docs WHERE role = 'memo')"
        hits = _fts(terms, where=memo_too, args=tuple(intent))
        lists["doc_intent"] = own + [u for u in hits if u not in own]
    weights = {"entity": 3.0, "bm25_q": 1.0, "bm25_en": 1.0, "dense": 1.0, "doc_intent": 2.0,
               "hybrid70b": float(os.getenv("SFS_HYBRID_WEIGHT", "2.0"))}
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
                f"SELECT p.page_uid, d.role, d.family, d.superseded_by FROM pages p JOIN docs d ON d.doc_id=p.doc_id "
                f"WHERE p.page_uid IN ({','.join('?' * len(fused))})",
                tuple(fused),
            )
        }
        for uid, s in fused.items():
            m = meta.get(uid)
            if m is None:
                continue
            prior = 1.0 if m["family"] in intent else ROLE_PRIOR.get(m["role"], 0.4)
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
    # pin the named product's own sheet section the question asks about (FS-009 "Drehzahl … BS-6,1 in Holz?": its
    # installation page fell out of the top 8 in one of three runs, then the writer correctly said "not answerable")
    pins = _section_pins(question + " " + (en_query or ""), keys)
    if pins:
        top = [p for p in pool[:k] if p[1] not in pins]
        pool = [(1.0, u) for u in pins] + top
    items: list[EvidenceItem] = []
    for s, uid in pool[:k]:
        it = _page_item(uid, f"P{len(items) + 1}", s)
        if it:
            items.append(it)
    info = {name: len(v) for name, v in lists.items()}
    return items, info
