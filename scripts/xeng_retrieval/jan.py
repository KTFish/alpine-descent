"""Jan's retrieval (feat/jev-binary-filter-design, src/rag.py retrieve) over Ghassen's sqlite chunks, top 20.

    cd ../wt-jan && uv run --project . python <abs path>/jan.py
As jan_service.py --corpus ghassen: load_chunks_from_sqlite (searchable=1, is_latest=1), BM25 with his heuristics,
alpha 2.0. Two variants: "plain" (no gate weights) and "kev" (his cards on our Kev @127.0.0.1:8009, tau 0.5,
scope_weights soft boost; a gate reject = empty list).
"""
import json
import os
import statistics
import sys
import time
from pathlib import Path, PurePosixPath

sys.path.insert(0, os.getcwd())
WS = Path(__file__).resolve().parents[3]
os.environ.setdefault("KEV_ENDPOINT_URL", "http://127.0.0.1:8009")
os.environ.setdefault("KEV_API_KEY", "local-no-auth")

from src import rag  # noqa: E402
from src.kev_gate import classify_query_kev  # noqa: E402

OUT = WS / "data/derived/teammates/retrieval"
chunks = rag.load_chunks_from_sqlite(WS / "data/derived/teammates/ghassen/index/sfs.sqlite")
qs = [json.loads(x) for x in (OUT / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
for name in ("plain", "kev"):
    rows, lat = [], []
    for q in qs:
        t0 = time.perf_counter()
        weights, decision = None, "handle"
        if name == "kev":
            g = classify_query_kev(q["question"], tau=0.5)
            weights, decision = g.scope_weights, g.decision
        top = rag.retrieve(q["question"], chunks, top_k=20, scope_weights=weights, alpha=2.0)[0] if decision == "handle" else []
        ms = (time.perf_counter() - t0) * 1000
        lat.append(ms)
        rows.append({**q, "ranked": [[PurePosixPath(c.file.replace("\\", "/")).name, c.page] for c in top],
                     "ms": round(ms, 1), "gate": decision})
    (OUT / f"ranked_jan_{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print("jan", name, len(chunks), "chunks p50", round(statistics.median(lat)), "rejected", sum(r["gate"] != "handle" for r in rows))
