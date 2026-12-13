"""Hybrid retrieval (branch engine/hybrid-rag-70b, src/retrieval) over its index, top 20 chunks.

    cd ../wt-hybrid && uv run --project . python <abs path>/hybrid.py
Code match + BM25 + BGE-M3 dense (model server 127.0.0.1:8088) + RRF + bge-reranker-v2-m3, as built by
default_retriever(). Patched for measurement only: keep 20 instead of 6-8 and no prompt reordering, so the list is in
rank order. Two gates: "none" (everything) and its "core" (rules + Kev @127.0.0.1:8009); a gate reject = empty list.
"""
import json
import os
import statistics
import sys
import time
from pathlib import Path, PurePosixPath

sys.path.insert(0, os.getcwd())
WS = Path(__file__).resolve().parents[3]
os.environ.setdefault("SFS_INDEX_DIR", str(WS / "data/derived/engines/hybrid70b/index"))
os.environ.setdefault("RETRIEVAL_MODEL_URL", "http://127.0.0.1:8088")
os.environ.setdefault("KEV_ENDPOINT_URL", "http://127.0.0.1:8009")

from src.pipeline import everything, make_gate  # noqa: E402
from src.retrieval import merge  # noqa: E402
from src.retrieval.retrieve import default_retriever  # noqa: E402

merge.KEEP_MAX = merge.KEEP_MIN = 20
merge.prompt_order = lambda ranked: list(ranked)
OUT = WS / "data/derived/engines/retrieval"
R = default_retriever()
gates = {"none": everything, "core": make_gate("core", R.store.vocab)}
qs = [json.loads(x) for x in (OUT / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
for name, gate in gates.items():
    rows, lat = [], []
    for q in qs:
        t0 = time.perf_counter()
        pending = R.start(q["question"])
        g = gate(q["question"])
        res = R.finish(pending, g) if g.decision == "handle" else None
        ms = (time.perf_counter() - t0) * 1000
        lat.append(ms)
        ranked = [[PurePosixPath(c.file_path.replace("\\", "/")).name, c.page] for c in (res.chunks if res else [])]
        rows.append({**q, "ranked": ranked, "ms": round(ms, 1), "gate": g.decision})
    (OUT / f"ranked_hybrid_{name}.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    rejected = sum(r["gate"] != "handle" for r in rows)
    print("hybrid70b", name, len(rows), "p50", round(statistics.median(lat)), "rejected", rejected)
