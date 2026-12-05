"""Jan's latest pipeline (branch feat/jev-binary-filter-design @ 57686fe) as a local HTTP engine.

His code runs untouched from a git worktree; this file only wires it to the shared engine contract
(GET /health, POST /answer) so the chat UI and the benchmark runners can call it like our own engine.

Pipeline (his best configuration, kev_evaluation.md sections 2, 4 and 5):
  Kev gate (src/kev_gate.py, /v1/systemone, his 6-way gate card + 15 scope cards, tau 0.5)
  -> BM25 top 5 with his Kev folder soft boost (alpha 2.0) and his Product-Sheet / material-number heuristics
  -> apertus-v1-5-8b writer with his RAG_SYSTEM_PROMPT and length-verification note, temperature 0.

Deviation: his Kev weights (HF KtheFISH/alpinedescent-kev8b) are private, so his cards are sent to our Kev
service (alpine-descent/sfs-kev-apertus8b on the GPU node, tunnel 127.0.0.1:8009). Kev reads card text from the
request, so the cards are his; the weights answering them are ours. `--gate keera` uses his Keera 8B gate instead.

Corpora (`--corpus`):
  ghassen  Ghassen's newest ingest index (data/derived/teammates/ghassen/index/sfs.sqlite) through his
           `load_chunks_from_sqlite` (searchable = 1, is_latest = 1), retrieval via his `rag.retrieve`
           (kev_evaluation.md section 4). For the chat UI and our benchmarks.
  fields   Jakob's benchmark DB (fields-repaired.sqlite), exactly as his scripts/run_jacob_benchmark.py does it
           (one BM25 over all passages, passage-tag citations). Fills `passage_ids` for the 108-case scorer.

Start (from the worktree, so `src.*` resolves to Jan's code):
    cd D:/Projects/SFS-Track-Apertus-Hackathon-Basel/wt-jan
    uv run --project . python D:/Projects/SFS-Track-Apertus-Hackathon-Basel/alpinedescent/src/sfs_assistant/engines/services/jan_service.py --port 8202 --corpus ghassen
    uv run --project . python D:/Projects/SFS-Track-Apertus-Hackathon-Basel/alpinedescent/src/sfs_assistant/engines/services/jan_service.py --port 8212 --corpus fields

The worktree needs `resources/raw/SFS_HackApertus_Basel_2026` -> the SFS data folder (a junction) so his
doc_mapper can resolve per-product files on disk, as on his machine.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, os.getcwd())  # the worktree root: `src.*` and `resources` are Jan's

WORKSPACE = Path("D:/Projects/SFS-Track-Apertus-Hackathon-Basel")
OUR_ENV = WORKSPACE / "alpinedescent" / ".env"
GHASSEN_DB = WORKSPACE / "data/derived/teammates/ghassen/index/sfs.sqlite"
KIT_DIR = WORKSPACE / "data/derived/teammates/jakob/kit"
FIELDS_DB = KIT_DIR / "fields-repaired.sqlite"
WRITER_MODEL = "apertus-v1-5-8b"  # his writer (kev_evaluation.md)
TOP_K, ALPHA, TAU = 5, 2.0, 0.5  # his best configuration


def load_env() -> None:
    """LLM_* from our .env (keys are never printed); the writer is pinned to his 8B model."""
    if OUR_ENV.exists():
        for line in OUR_ENV.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())
    os.environ["LLM_NAME"] = WRITER_MODEL
    os.environ.setdefault("KEV_ENDPOINT_URL", "http://127.0.0.1:8009")
    os.environ.setdefault("KEV_API_KEY", "local-tunnel")  # our Kev service takes no key; his client requires one


load_env()

from src import rag  # noqa: E402
from src.gate import classify_query, create_client  # noqa: E402
from src.kev_gate import classify_query_kev  # noqa: E402


def _load_runner() -> Any:
    """His scripts/run_jacob_benchmark.py as a module (header format, abstention phrases, kit Store loader)."""
    path = Path(os.getcwd()) / "scripts" / "run_jacob_benchmark.py"
    spec = importlib.util.spec_from_file_location("jan_run_jacob_benchmark", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RUNNER = _load_runner()

# his gate categories -> our refusal categories
REFUSAL = {
    "commercial": "commercial",
    "wind_calc": "wind_load_design",
    "out_of_portfolio": "third_party_product",
    "off_topic": "off_topic",
}
_CITE = re.compile(r"\[([^\[\]]+?) p\.\s?(\d+)\]")
_LANG_MARKERS = {
    "de": "welche welcher welchen wie was ist sind kann ich muss mit für und der die das ein eine länge holz beton schraube tülle materialnummer gibt es nicht",
    "fr": "quelle quel quelles quels est que pour avec sans peut on puis je le la les du des une béton bois vis",
    "it": "quale quali qual è per con senza posso il lo la gli della delle calcestruzzo legno vite",
    "en": "which what is are can i use with for the a an on of wood concrete screw length",
}


def detect_lang(q: str, hint: str | None) -> str:
    if hint in {"de", "en", "fr", "it"}:
        return hint
    words = set(re.findall(r"[^\W\d_]+", q.casefold()))
    scores = {lang: len(words & set(m.split())) for lang, m in _LANG_MARKERS.items()}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] else "en"


class Engine:
    def __init__(self, corpus: str, gate: str) -> None:
        self.corpus, self.gate = corpus, gate
        self.client = create_client(timeout=rag.DEFAULT_GENERATION_TIMEOUT, max_retries=1)
        t0 = time.perf_counter()
        if corpus == "ghassen":
            self.chunks = rag.load_chunks_from_sqlite(GHASSEN_DB)
            self.count = len(self.chunks)
        else:
            self._load_fields()
        self.load_s = round(time.perf_counter() - t0, 2)

    # ---- fields corpus: run_jacob_benchmark.py's index, built once
    def _load_fields(self) -> None:
        from rank_bm25 import BM25Okapi

        store_cls = RUNNER._load_store_class(KIT_DIR)
        self.passages: list[dict[str, Any]] = []
        with store_cls.open(FIELDS_DB) as conn:
            store = store_cls(conn)
            rows = conn.execute(
                "SELECT e.id, d.path, e.page, e.sheet, e.cells, e.headers, e.excerpt "
                "FROM evidence e JOIN document d ON d.id = e.document_id ORDER BY e.id"
            ).fetchall()
            for pid, path, page, _sheet, _cells, headers, excerpt in rows:
                source = store.source(pid)
                h, x = (headers or "").strip(), (excerpt or "").strip()
                text = f"{h}\n{x}" if h else x
                self.passages.append({
                    "id": pid, "path": path, "page": page if page is not None else 1, "text": text,
                    "source": source, "tag": RUNNER._format_header(source),
                    "chunk": rag.Chunk(file=path, page=page if page is not None else 1, text=text),
                })
        self.bm25 = BM25Okapi([rag.tokenize(p["text"]) for p in self.passages])
        self.count = len(self.passages)

    def config(self) -> dict[str, Any]:
        return {
            "branch": "feat/jev-binary-filter-design@57686fe",
            "gate": (f"kev (Jan's cards, our Kev weights at {os.environ['KEV_ENDPOINT_URL']}, tau {TAU})"
                     if self.gate == "kev" else self.gate),
            "corpus": self.corpus,
            "db": str(GHASSEN_DB if self.corpus == "ghassen" else FIELDS_DB),
            "chunks": self.count, "load_s": self.load_s, "alpha": ALPHA, "top_k": TOP_K, "model": WRITER_MODEL,
        }

    # ---- one question
    def answer(self, question: str, lang_hint: str | None) -> dict[str, Any]:
        trace: list[dict[str, Any]] = []
        lang = detect_lang(question, lang_hint)

        def stage(name: str, t0: float, **info: Any) -> None:
            trace.append({"stage": name, "ms": round((time.perf_counter() - t0) * 1000, 1), "info": info})

        def out(route: str, text: str, sources: list[dict[str, Any]], refusal: str | None = None,
                clarify: str | None = None, pids: list[int] | None = None) -> dict[str, Any]:
            return {"route": route, "answer": text, "confidence": None, "refusal_category": refusal,
                    "clarifying_question": clarify, "lang": lang, "sources": sources,
                    "passage_ids": pids or [], "trace": trace}

        # 1. gate
        t0 = time.perf_counter()
        allowed: list[str] | None = None
        weights: dict[str, float] | None = None
        if self.gate == "kev":
            g = classify_query_kev(question, tau=TAU)
            weights = g.scope_weights
        elif self.gate == "keera":
            g = classify_query(question, client=self.client, model=WRITER_MODEL)
            allowed = g.resolved_files or g.mapped_paths
        else:
            g = None
        if g is not None:
            stage("gate", t0, decision=g.decision, reason=g.reason_category,
                  scope=sorted((weights or {}).keys())[:8] or (allowed or [])[:8])
            if g.decision == "reject":
                return out("refuse", f"Query rejected by filter gate (reason: {g.reason_category}).", [],
                           REFUSAL.get(g.reason_category, "off_topic"))
            if g.decision == "clarify":
                text = f"Query flagged for clarification by filter gate (reason: {g.reason_category})."
                return out("clarify", text, [], clarify=text)

        # 2. retrieval + 3. generation
        if self.corpus == "ghassen":
            return self._answer_chunks(question, allowed, weights, stage, out)
        return self._answer_fields(question, weights, stage, out)

    def _generate(self, question: str, context: str, top_chunks: list[Any]) -> str:
        note = rag._build_length_verification_note(question, top_chunks)
        user = f"Context:\n{context}"
        if note:
            user += f"\n\n{note}"
        user += f"\n\nQuestion:\n{question}"
        resp = self.client.chat.completions.create(
            model=WRITER_MODEL,
            messages=[{"role": "system", "content": rag.RAG_SYSTEM_PROMPT}, {"role": "user", "content": user}],
            temperature=0, timeout=rag.DEFAULT_GENERATION_TIMEOUT,
        )
        choices = getattr(resp, "choices", None) or []
        return (choices[0].message.content or "").strip() if choices else ""

    def _answer_chunks(self, question, allowed, weights, stage, out):  # rag.answer_query, step by step
        t0 = time.perf_counter()
        top, candidates, fallback = rag.retrieve(question, self.chunks, top_k=TOP_K, allowed_prefixes=allowed,
                                                 scope_weights=weights, alpha=ALPHA)
        stage("retrieve", t0, candidates=candidates, fallback=fallback, top=[f"{c.file} p.{c.page}" for c in top])
        if not top:
            return out("refuse", "No relevant excerpts found in the indexed documents.", [], "not_documented")
        t0 = time.perf_counter()
        text = self._generate(question, rag._format_context(top), top)
        stage("generate", t0, chars=len(text))
        if RUNNER._is_abstention(text):
            return out("refuse", text, [], "not_documented")
        by_key = {(c.file, c.page): c for c in top}
        by_name = {(Path(c.file).name, c.page): c for c in top}
        sources: list[dict[str, Any]] = []
        for m in _CITE.finditer(text):
            file, page = m.group(1).strip(), int(m.group(2))
            c = by_key.get((file, page)) or by_name.get((Path(file).name, page))
            if c is None:
                continue  # cites something it was not given
            if any(s["path"] == c.file and s["page_pdf"] == c.page for s in sources):
                continue
            sources.append({"doc_id": c.file, "label": f"{Path(c.file).stem}, p. {c.page}",
                            "page": c.page, "page_pdf": c.page, "path": c.file})
        return out("rag", text, sources)

    def _answer_fields(self, question, weights, stage, out):  # run_jacob_benchmark.py, per question
        t0 = time.perf_counter()
        P = self.passages
        raw = self.bm25.get_scores(rag.tokenize(question))
        if weights:
            items = list(weights.items())
            scores = [float(raw[i]) * (1.0 + ALPHA * max(
                (w for k, w in items if rag._matches_any_prefix(P[i]["path"], [k])), default=0.0))
                for i in range(len(P))]
        else:
            scores = [float(s) for s in raw]
        exact_ids = rag._EXACT_ID_RE.findall(question)
        if exact_ids:
            pats = [re.compile(rf"\b{re.escape(v)}\b") for v in exact_ids]
            exact = {i for i, p in enumerate(P) if any(pat.search(p["text"]) for pat in pats)}
            ranked = sorted(range(len(P)), key=lambda i: (i in exact, P[i]["path"].startswith("Product Sheets/"),
                                                          scores[i]), reverse=True)[:TOP_K]
        else:
            ranked = sorted(range(len(P)), key=lambda i: (P[i]["path"].startswith("Product Sheets/") and
                                                          scores[i] > 0.0, scores[i]), reverse=True)[:TOP_K]
        top = [P[i] for i in ranked]
        stage("retrieve", t0, top=[p["tag"] for p in top], passage_ids=[p["id"] for p in top])
        t0 = time.perf_counter()
        context = "\n\n".join(f"{p['tag']}\n{p['text']}" for p in top)
        text = self._generate(question, context, [p["chunk"] for p in top])
        stage("generate", t0, chars=len(text))
        cited = [p for i, p in enumerate(top) if p["tag"] in text and p["id"] not in {q["id"] for q in top[:i]}]
        if RUNNER._is_abstention(text):
            return out("refuse", text, [], "not_documented")
        # passage_ids: every passage his rule cites (several share a page tag, as in his runner);
        # sources: one display entry per page / sheet
        sources, pids = [], []
        for p in cited:
            s = p["source"]
            pids.append(p["id"])
            page = s.get("page")
            if any(x["path"] == s["path"] and x["page"] == page and page is not None for x in sources):
                continue
            where = f"p. {page}" if page is not None else f"{s.get('sheet', '')} {s.get('cells', '')}".strip()
            sources.append({"doc_id": s["path"], "label": f"{Path(s['path']).stem}, {where}",
                            "page": page, "page_pdf": page, "path": s["path"]})
        return out("rag", text, sources, pids=pids)


def make_handler(engine: Engine) -> type[BaseHTTPRequestHandler]:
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
                return self._json(200, {"ok": True, "engine": "jan", "config": engine.config()})
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") != "/answer":
                return self._json(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                q = str(body.get("question") or "").strip()
                if not q:
                    return self._json(400, {"error": "question is required"})
                self._json(200, engine.answer(q, body.get("lang_hint")))
            except Exception as exc:
                traceback.print_exc()
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"[:500]})

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write("[jan] " + fmt % args + "\n")

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8202)
    ap.add_argument("--corpus", choices=("ghassen", "fields"), default="ghassen")
    ap.add_argument("--gate", choices=("kev", "keera", "none"), default="kev")
    args = ap.parse_args()
    engine = Engine(args.corpus, args.gate)
    print(json.dumps({"listening": f"127.0.0.1:{args.port}", **engine.config()}), flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(engine)).serve_forever()


if __name__ == "__main__":
    main()
