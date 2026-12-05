"""Ghassen's pipeline (branch ghassen/full-pipeline, untouched) as a local engine service.

Runs his code from his worktree: core gate (Kev only since 7f31df1) in parallel with hybrid retrieval (code match, BM25, BGE-M3
dense, RRF, bge rerank) -> table-fact lookup -> Apertus-70B claim writer with deterministic checks. The same
components scripts/run_pipeline.py builds for `--gate core --generator apertus`.

Start (needs the SSH tunnels to the GPU node: Kev on :8009, embed/rerank model server on :8088):

    cd D:/Projects/SFS-Track-Apertus-Hackathon-Basel/wt-ghassen
    SFS_INDEX_DIR=D:/Projects/SFS-Track-Apertus-Hackathon-Basel/data/derived/teammates/ghassen/index \
    RETRIEVAL_MODEL_URL=http://127.0.0.1:8088 \
    uv run --project . python D:/Projects/SFS-Track-Apertus-Hackathon-Basel/alpinedescent/src/sfs_assistant/engines/services/ghassen_service.py --port 8201

LLM_NAME / LLM_BASE_URL / LLM_API_KEY are read from alpinedescent/.env (or the environment).

HTTP contract (shared by all teammate engines):
    GET  /health  -> {"ok": true, "engine": "ghassen", "config": {...}}
    POST /answer  {"question": str, "lang_hint": str|null} -> route, answer, confidence, refusal_category,
                  clarifying_question, lang, sources[{doc_id,label,page,page_pdf,path}], passage_ids, trace
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, os.getcwd())  # Ghassen's worktree: `src.` resolves to his code

WORKSPACE = Path(__file__).resolve().parents[5]  # .../SFS-Track-Apertus-Hackathon-Basel
DEFAULTS = {
    "SFS_INDEX_DIR": str(WORKSPACE / "data" / "derived" / "teammates" / "ghassen" / "index"),
    "RETRIEVAL_MODEL_URL": "http://127.0.0.1:8088",
    "KEV_ENDPOINT_URL": "http://127.0.0.1:8009",
}
for _k, _v in DEFAULTS.items():
    os.environ.setdefault(_k, _v)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(WORKSPACE / "alpinedescent" / ".env")  # LLM_* (does not override what is already set)

from src.generation import ApertusGenerator  # noqa: E402
from src.generation.lang import detect  # noqa: E402
from src.generation.llm import model_writer  # noqa: E402
from src.pipeline import everything, make_gate, run  # noqa: E402
from src.retrieval.retrieve import default_retriever  # noqa: E402

CONFIDENCE = {"high": "Hoch", "medium": "Mittel", "low": "Niedrig"}
# his gate categories -> our refusal categories
REFUSAL = {
    "commercial": "commercial",
    "wind_calc": "wind_load_design",
    "out_of_portfolio": "third_party_product",
    "off_topic": "off_topic",
}

RETRIEVER = default_retriever()
GATE = make_gate("core", RETRIEVER.store.vocab)
GENERATOR = ApertusGenerator(RETRIEVER.store)
CONFIG = {
    "branch": "ghassen/full-pipeline",
    "gate": "core (Kev only @ " + os.environ["KEV_ENDPOINT_URL"] + ")",
    "retrieval": "code match + BM25 + BGE-M3 dense, RRF, bge-reranker-v2-m3 @ " + os.environ["RETRIEVAL_MODEL_URL"],
    "generator": f"ApertusGenerator (fact lookup on) · {model_writer()}",
    "index": os.environ["SFS_INDEX_DIR"],
    "chunks": len(getattr(RETRIEVER.store, "chunks", []) or []),
}


def _source(file_path: str, page: int | None) -> dict[str, Any]:
    stem = Path(file_path).stem
    return {
        "doc_id": file_path,
        "label": f"{stem}, p. {page}" if page is not None else stem,
        "page": page,
        "page_pdf": page,
        "path": file_path.replace("\\", "/"),
    }


def answer(question: str, lang_hint: str | None) -> dict[str, Any]:
    r = run(question, GATE, RETRIEVER, GENERATOR)
    a = r.answer
    refusal = None
    if a.kind == "answer":
        route = "rag"
    elif a.kind == "clarify":
        route = "clarify"
    elif a.kind == "not_documented":
        route, refusal = "refuse", "not_documented"
    else:  # refuse: the gate's reason (in_domain refusals come from the writer = not documented)
        route, refusal = "refuse", REFUSAL.get(r.gate.reason_category, "not_documented")
    sources, seen = [], set()
    for c in a.citations:
        key = (c.file_path, c.page)
        if key not in seen:
            seen.add(key)
            sources.append(_source(c.file_path, c.page))
    trace = [{"stage": "gate", "ms": round(r.timings_ms.get("gate", 0.0), 1),
              "info": {"decision": r.gate.decision, "reason": r.gate.reason_category, "error": r.gate_error}}]
    trace.append({"stage": "retrieve", "ms": round(r.timings_ms.get("retrieval_after_gate", 0.0), 1),
                  "info": {"chunks": len(r.retrieval.chunks) if r.retrieval else 0}})
    trace.append({"stage": "generate", "ms": round(r.timings_ms.get("generation", 0.0), 1),
                  "info": {"kind": a.kind, "model": a.model, **{k: round(v, 1) for k, v in a.timings_ms.items()}}})
    lang = lang_hint if lang_hint in ("de", "en", "fr", "it") else detect(question)
    return {
        "route": route,
        "answer": a.text,
        "confidence": CONFIDENCE.get(a.confidence or ""),
        "refusal_category": refusal,
        "clarifying_question": a.clarifying_question,
        "lang": lang,
        "sources": sources,
        "passage_ids": [],
        "trace": trace,
        "total_ms": round(r.timings_ms.get("total", 0.0), 1),
    }


def retrieve(question: str) -> dict[str, Any]:
    """His retrieval alone, over all folders (the caller has already gated): ranked (file, physical page) pairs.
    Used by our RAG path as one more RRF list (alpinedescent retrieval/search.py, FLAGS.ghassen_retriever)."""
    import time

    t0 = time.perf_counter()
    res = RETRIEVER.retrieve(question, everything(question))
    chunks = list(res.chunks) if res else []
    # finish() returns prompt order (r1, r3, r5, ..., r6, r4, r2); undo it to get rank order
    half = (len(chunks) + 1) // 2
    ranked: list[Any] = [None] * len(chunks)
    ranked[0::2], ranked[1::2] = chunks[:half], chunks[half:][::-1]
    hits = []
    for c in ranked:
        key = (c.file_path.replace("\\", "/"), c.page)
        if key not in hits:
            hits.append(key)
    return {"hits": [{"path": f, "page": pg} for f, pg in hits], "ms": round((time.perf_counter() - t0) * 1000, 1)}


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/health":
            return self._json(200, {"ok": True, "engine": "ghassen", "config": CONFIG})
        return self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") not in ("/answer", "/retrieve"):
            return self._json(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            q = str(body.get("question") or "").strip()
            if not q:
                return self._json(400, {"error": "question missing"})
            if self.path.rstrip("/") == "/retrieve":
                return self._json(200, retrieve(q))
            return self._json(200, answer(q, body.get("lang_hint")))
        except Exception as exc:
            traceback.print_exc()
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"[:500]})

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[ghassen] " + fmt % args + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8201)
    args = ap.parse_args()
    print(f"[ghassen] serving on 127.0.0.1:{args.port} · {json.dumps(CONFIG, ensure_ascii=False)}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
