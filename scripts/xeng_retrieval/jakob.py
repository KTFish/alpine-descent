"""Jakob's retrieval over his benchmark DB (fields-repaired.sqlite), top 20 passages. Stdlib only.

    cd ../data/derived/teammates/jakob/kit && uv run --no-project --python 3.12 python <abs path>/jakob.py
"passage": the kit's Store.passage_search (FTS5 bm25 over passage text, OR of the question's terms), unscoped, as
answer() calls it when no typed fact matched. "field": FTS5 bm25 over field_passage with the DB's stored field weights
(6, 3, 2, 1). The field index's identifier channel (hex-encoded product keys) is not queried: the query builder of
the reference runtime (commit 4c59668) is not published.
"""
import json
import os
import re
import sqlite3
import statistics
import sys
import time
from pathlib import Path, PurePosixPath

sys.path.insert(0, os.getcwd())
from src.evidence import Store, normalize  # noqa: E402

WS = Path(__file__).resolve().parents[3]
OUT = WS / "data/derived/teammates/retrieval"
db = sqlite3.connect((Path.cwd() / "fields-repaired.sqlite").as_uri() + "?mode=ro", uri=True)
store = Store(db)
loc = {r[0]: (PurePosixPath(r[1]).name, r[2] if r[2] is not None else r[3])
       for r in db.execute("SELECT e.id, d.path, e.page, e.sheet FROM evidence e JOIN document d ON d.id=e.document_id")}


def field(question, limit=20):
    terms = list(dict.fromkeys(re.findall(r"[^\W_]+", normalize(question))))[:32]
    if not terms:
        return []
    q = " OR ".join(f'"{t}"' for t in terms)
    return [r[0] for r in db.execute(
        "SELECT rowid FROM field_passage WHERE field_passage MATCH ? ORDER BY bm25(field_passage, 6.0, 3.0, 2.0, 1.0), rowid LIMIT ?",
        (q, limit))]


qs = [json.loads(x) for x in (OUT / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
for name, fn in (("passage", lambda q: store.passage_search(q, None, limit=20)), ("field", field)):
    rows, lat = [], []
    for q in qs:
        t0 = time.perf_counter()
        ids = fn(q["question"])
        ms = (time.perf_counter() - t0) * 1000
        lat.append(ms)
        rows.append({**q, "ranked": [list(loc[i]) for i in ids], "ms": round(ms, 1)})
    (OUT / f"ranked_jakob_{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print("jakob", name, len(rows), "p50", round(statistics.median(lat), 1))
