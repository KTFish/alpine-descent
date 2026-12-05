"""Our retrieval (feat/core-pipeline search.search, the RAG path) over data/derived/sfs.db, top 20 pages.

    uv run python -m scripts.xeng_retrieval.ours
No LLM: the English rewrite (an Apertus call in the pipeline) is skipped, en_query = question for EN questions only.
Pages are physical PDF pages (Source.page_pdf). Dense and reranker are off, as in the shipped pipeline (FLAGS).
"""
import json
import statistics
import time
from pathlib import Path, PurePosixPath

from src.sfs_assistant.core import lang as langmod
from src.sfs_assistant.gates import premise
from src.sfs_assistant.retrieval import search

OUT = Path(__file__).resolve().parents[3] / "data/derived/teammates/retrieval"
rows, lat = [], []
for q in map(json.loads, (OUT / "questions.jsonl").read_text(encoding="utf-8").splitlines()):
    t0 = time.perf_counter()
    pr = premise.check(q["question"])
    en = q["question"] if langmod.detect(q["question"]) == "en" else None
    items, _ = search.search(q["question"], en, pr.resolved, k=20)
    ms = (time.perf_counter() - t0) * 1000
    lat.append(ms)
    ranked = [[PurePosixPath((it.source.path or "").replace("\\", "/")).name, it.source.page_pdf] for it in items]
    rows.append({**q, "ranked": ranked, "ms": round(ms, 1)})
(OUT / "ranked_ours.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
print("ours", len(rows), "p50", statistics.median(lat))
