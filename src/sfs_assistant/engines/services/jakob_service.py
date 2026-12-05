"""Jakob's benchmark-kit pipeline as a local HTTP engine (typed facts + BM25 + Apertus-8B evidence decision).

The code is Jakob's, untouched: `src/answer.py` (+ `src/model.py`, `src/evidence.py`) from his team benchmark kit
(release `team-benchmark-rev3-repaired-r1`), retrieving from the kit's `fields-repaired.sqlite`. This file only
wraps `answer(store, question, model, gold=None)` in the common teammate-engine HTTP contract. No gold evidence
is ever passed. Note: this is the kit's typed-facts pipeline, not the unpublished "Standard 8B" runtime
(commit 4c59668) that produced reference-baseline.json.

Start (kit dir = data/derived/teammates/jakob/kit, outside git; stdlib only):

    cd D:/Projects/SFS-Track-Apertus-Hackathon-Basel/data/derived/teammates/jakob/kit
    uv run --no-project --python 3.12 python \
        D:/Projects/SFS-Track-Apertus-Hackathon-Basel/alpinedescent/src/sfs_assistant/engines/services/jakob_service.py \
        --port 8203

LLM_API_KEY / LLM_BASE_URL are read from the environment or alpinedescent/.env (--env); model pinned to
apertus-v1-5-8b at temperature 0 (as in his kit).

Contract:
    GET  /health  -> {"ok": true, "engine": "jakob", "config": {...}}
    POST /answer  {"question": str, "lang_hint": str|null}
              -> {"route", "answer", "confidence", "refusal_category", "clarifying_question", "lang", "sources",
                  "passage_ids", "trace", "outcome"}
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, os.getcwd())  # the kit dir: `src` is Jakob's package

from src.answer import answer, language  # noqa: E402
from src.evidence import Store, normalize  # noqa: E402
from src.model import Apertus, ModelError  # noqa: E402

MODEL = "apertus-v1-5-8b"
DATA_ROOT = Path("D:/Projects/SFS-Track-Apertus-Hackathon-Basel/data/SFS_HackApertus_Basel_2026")
PRICE = re.compile(r"\b(price|prices|pricing|cost|preis\w*|kosten|kostet|prix|prezzo|listino|ean|gtin|webshop|shop)\b")
ROUTE = {"answer": "rag", "sourced_correction": "rag", "clarification": "clarify", "insufficient_evidence": "refuse"}


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.strip().partition("=")
        if key in {"LLM_API_KEY", "LLM_BASE_URL"} and value:
            os.environ.setdefault(key, value.strip().strip('"'))


def local_path(stored: str) -> str:
    """His stored path, relative to the SFS data root; repairs the zip's cp437 mojibake if that resolves a file."""
    if (DATA_ROOT / stored).exists():
        return stored
    try:
        fixed = stored.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return stored
    return fixed if (DATA_ROOT / fixed).exists() else stored


def to_source(src: dict[str, Any]) -> dict[str, Any]:
    path = local_path(src["path"])
    stem = PurePosixPath(path).stem
    page = src.get("page")
    if page is not None:
        label = f"{stem}, p. {page}"
    else:
        label = f"{stem}, {src.get('sheet', '')} {src.get('cells', '')}".strip()
    return {"doc_id": path, "label": label, "page": page, "page_pdf": page, "path": path}


class Engine:
    def __init__(self, db: Path) -> None:
        self.db = db.resolve()
        self.model = Apertus(MODEL)

    def config(self) -> dict[str, Any]:
        return {"model": MODEL, "db": self.db.name, "pipeline": "kit src/answer.py (typed facts + BM25 + 8B decision)"}

    def answer(self, question: str, lang_hint: str | None) -> dict[str, Any]:
        trace: dict[str, Any] = {}
        t0 = time.perf_counter()
        with Store.open(self.db) as db:  # one read-only connection per request: thread-safe
            result = answer(Store(db), question, self.model, gold=None, trace=trace)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        outcome = result["outcome"]
        route = ROUTE.get(outcome, "refuse")
        sources = [to_source(c) for c in result["citations"]]
        text = result["answer"]
        if route == "rag" and sources:
            text = f"{text} ({'; '.join(dict.fromkeys(s['label'] for s in sources))})"
        refusal = None
        if route == "refuse":
            refusal = "commercial" if PRICE.search(normalize(question)) else "not_documented"
        return {
            "route": route,
            "answer": text,
            "confidence": None,
            "refusal_category": refusal,
            "clarifying_question": result["answer"] if route == "clarify" else None,
            "lang": language(normalize(question)),
            "sources": sources,
            "passage_ids": [c["id"] for c in result["citations"]],
            "trace": [{"stage": "jakob_answer", "ms": ms, "info": {
                "outcome": outcome,
                "verifier": trace.get("verifier"),
                "bm25": len(trace.get("bm25_sources", [])),
                "packet": len(trace.get("packet_sources", {})),
            }}],
            "outcome": outcome,
        }


def handler(engine: Engine) -> type[BaseHTTPRequestHandler]:
    class H(BaseHTTPRequestHandler):
        def _json(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.rstrip("/") == "/health":
                return self._json(200, {"ok": True, "engine": "jakob", "config": engine.config()})
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") != "/answer":
                return self._json(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                question = str(body.get("question") or "").strip()
                if not question:
                    return self._json(400, {"error": "question is required"})
                self._json(200, engine.answer(question, body.get("lang_hint")))
            except ModelError as exc:
                self._json(502, {"error": f"model: {exc}"})
            except Exception as exc:  # surface to the adapter
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"[:500]})

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write("jakob_service: " + fmt % args + "\n")

    return H


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8203)
    ap.add_argument("--db", type=Path, default=Path("fields-repaired.sqlite"))
    ap.add_argument("--env", type=Path, default=Path(__file__).resolve().parents[4] / ".env")
    args = ap.parse_args()
    load_env(args.env)
    os.environ["LLM_NAME"] = MODEL
    engine = Engine(args.db)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(engine))
    print(f"jakob engine on http://127.0.0.1:{args.port} ({engine.config()})", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
