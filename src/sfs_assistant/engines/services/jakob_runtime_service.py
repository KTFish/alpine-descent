"""Jakob's released runtime (branch jacob_dev/release/clef-hybrid-runtime, tag clef-hybrid-runtime-v1) as a local
HTTP engine. His code is untouched; this file builds his pipeline exactly as `src/__main__.py` does for the chosen
`--pipeline` and wraps it in the common teammate-engine contract.

    --pipeline clef-retry  (his CLI default, engine `jakob`, port 8203): unit-aware BM25 packet (8 passages) ->
        Clef gate (Cloudflare clef-flash + his adapter, GPU worker) -> pass: answer-only 8B prompt, unclear:
        standard 8B prompt, block: one hybrid retry (field BM25 + identifiers + multilingual E5-small, RRF) -> Clef
        again -> block: localized abstention.
    --pipeline baseline    (engine `jakob_std8b`, port 8213): "Standard 8B" (retrieval-first, unit search with sheet
        routing, apertus-v1-5-8b), the pipeline behind his 74/52/35/21 reference.

Start (worktree wt-jakob = git worktree of the release branch; data outside git):

    cd D:/Projects/SFS-Track-Apertus-Hackathon-Basel/wt-jakob
    uv run --project . python D:/Projects/SFS-Track-Apertus-Hackathon-Basel/alpinedescent/src/sfs_assistant/engines/services/jakob_runtime_service.py --port 8203 --pipeline clef-retry
    uv run --project . python D:/Projects/SFS-Track-Apertus-Hackathon-Basel/alpinedescent/src/sfs_assistant/engines/services/jakob_runtime_service.py --port 8213 --pipeline baseline

Env: LLM_API_KEY / LLM_BASE_URL (from alpinedescent/.env); SFS_EVIDENCE_DB (default: the kit's
fields-repaired.sqlite); for clef-retry also SFS_DENSE_INDEX, SFS_DENSE_MODEL and SFS_CLEF_COMMAND (an ssh command
that starts `src.clef_worker` on the GPU node; packets travel over stdin/stdout only). Defaults below.

One worker thread owns the SQLite connection, the pipeline and the Clef worker, so requests are serialized
(as his batch command does); /health answers immediately from the HTTP threads.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import sys
import threading
import time
from contextlib import ExitStack
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, os.getcwd())  # the worktree: `src` is Jakob's package

from src.answer import language  # noqa: E402
from src.clef_pipeline import configure_clef  # noqa: E402
from src.evidence import Store, normalize  # noqa: E402
from src.model import DEFAULT_MODEL, ModelError  # noqa: E402
from src.retrieval_first import RetrievalApertus, answer_retrieval_first  # noqa: E402
from src.sheet_routing import SheetRouting  # noqa: E402
from src.unit_search import retrieve_units  # noqa: E402

if os.name == "nt":
    # His ClefClient.read waits on the worker's stdout pipe with `selectors`, which Windows supports only for sockets
    # (WinError 10038). Same semantics on Windows: wait up to `timeout` for one line on a reader thread, then parse
    # and validate exactly as his read() does. Nothing else in his code is changed.
    import src.clef_protocol as _clef_protocol

    def _read(self: Any, timeout: float) -> dict[str, Any]:
        box: dict[str, str] = {}
        reader = threading.Thread(target=lambda: box.setdefault("line", self.process.stdout.readline()), daemon=True)
        reader.start()
        reader.join(timeout)
        if reader.is_alive():
            raise ValueError("Clef worker response timed out")
        try:
            response = json.loads(box.get("line", ""))
        except ValueError as exc:
            raise ValueError("Clef worker did not return a JSON response") from exc
        if not isinstance(response, dict):
            raise ValueError("Clef worker returned an invalid response")
        return response

    _clef_protocol.ClefClient.read = _read

ROOT = Path("D:/Projects/SFS-Track-Apertus-Hackathon-Basel")
DATA_ROOT = ROOT / "data" / "SFS_HackApertus_Basel_2026"
JAKOB = ROOT / "data" / "derived" / "teammates" / "jakob"
NODE_PY = "/mnt/SFS-qXNzBA6Y/clef/venv/bin/python"
NODE_DIR = "/mnt/SFS-qXNzBA6Y/clef"
DEFAULT_CLEF_COMMAND = (
    f"ssh -o BatchMode=yes -o ServerAliveInterval=30 {os.getenv('SFS_GPU_NODE', 'root@gpu-node')} "
    f"cd {NODE_DIR}/code && {NODE_PY} -m src.clef_worker --snapshot {NODE_DIR}/snapshot "
    f"--manifest {NODE_DIR}/release.json --adapter {NODE_DIR}/adapter"
)
DEFAULTS = {
    "SFS_EVIDENCE_DB": str(JAKOB / "kit" / "fields-repaired.sqlite"),
    "SFS_DENSE_INDEX": str(JAKOB / "e5-fields-repaired.npz"),
    "SFS_DENSE_MODEL": str(JAKOB / "e5-small"),
    "SFS_CLEF_COMMAND": DEFAULT_CLEF_COMMAND,
}
PRICE = re.compile(r"\b(price|prices|pricing|cost|preis\w*|kosten|kostet|prix|prezzo|listino|ean|gtin|webshop|shop)\b")
ROUTE = {"answer": "rag", "sourced_correction": "rag", "clarification": "clarify", "insufficient_evidence": "refuse"}
ENGINE = {"clef-retry": "jakob", "baseline": "jakob_std8b"}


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
    label = f"{stem}, p. {page}" if page is not None else f"{stem}, {src.get('sheet', '')} {src.get('cells', '')}".strip()
    return {"doc_id": path, "label": label, "page": page, "page_pdf": page, "path": path}


class Engine:
    """Owns his store, pipeline and (for Clef) the GPU worker on one thread, as his CLI does."""

    def __init__(self, pipeline: str) -> None:
        self.pipeline = pipeline
        self.database = Path(os.environ["SFS_EVIDENCE_DB"])
        self.jobs: queue.Queue[tuple[str, queue.Queue[Any]]] = queue.Queue()
        self.ready = threading.Event()
        self.error: str | None = None
        threading.Thread(target=self._run, daemon=True).start()

    def config(self) -> dict[str, Any]:
        return {"branch": "jacob_dev/release/clef-hybrid-runtime@6bfc4ad", "pipeline": self.pipeline,
                "model": DEFAULT_MODEL, "db": self.database.name, "ready": self.ready.is_set(), "error": self.error,
                "clef_worker": "GPU node over ssh" if self.pipeline.startswith("clef") else None}

    def _build(self, stack: ExitStack) -> tuple[Store, Any, Any]:  # mirrors src/__main__.py
        connection = stack.enter_context(Store.open(self.database))
        if connection.execute("PRAGMA application_id").fetchone()[0] != 0x414C5044:
            raise ValueError("Expected an Alpine Descent SQLite evidence store")
        store = Store(connection)
        if self.pipeline in ("clef-retry", "clef-direct"):
            model = RetrievalApertus(DEFAULT_MODEL)
            retry = self.pipeline == "clef-retry"
            fn = partial(configure_clef(stack, store, self.database, use_retry=retry), use_retry=retry)
        elif self.pipeline == "baseline":
            if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='field_index_metadata'").fetchone():
                raise ValueError("field index missing")
            model = RetrievalApertus(DEFAULT_MODEL)
            fn = partial(answer_retrieval_first, search=partial(retrieve_units, routing=SheetRouting(store)))
        else:
            raise ValueError(f"unsupported pipeline {self.pipeline}")
        return store, model, fn

    def _run(self) -> None:
        with ExitStack() as stack:
            try:
                store, model, fn = self._build(stack)
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"[:500]
                print(f"startup failed: {self.error}", file=sys.stderr, flush=True)
                return
            self.ready.set()
            print(f"jakob {self.pipeline} ready", flush=True)
            while True:
                question, reply = self.jobs.get()
                t0 = time.perf_counter()
                try:
                    reply.put(("ok", fn(store, question, model), (time.perf_counter() - t0) * 1000))
                except Exception as exc:
                    reply.put(("err", exc, 0.0))

    def answer(self, question: str, lang_hint: str | None) -> dict[str, Any]:
        if not self.ready.wait(timeout=600):
            raise RuntimeError(f"engine not ready: {self.error}")
        reply: queue.Queue[Any] = queue.Queue()
        self.jobs.put((question, reply))
        status, result, ms = reply.get()
        if status == "err":
            raise result
        outcome = result.get("outcome", "error")
        route = ROUTE.get(outcome, "refuse")
        citations = result.get("citations") or []
        sources = list({s["path"] + str(s["page"]): s for s in map(to_source, citations)}.values())
        text = result.get("answer") or ""
        if route == "rag" and sources:
            text = f"{text} ({'; '.join(dict.fromkeys(s['label'] for s in sources))})"
        refusal = None
        if route == "refuse":
            refusal = "commercial" if PRICE.search(normalize(question)) else "not_documented"
        clef = result.get("clef") or {}
        return {
            "route": route,
            "answer": text,
            "confidence": None,
            "refusal_category": refusal,
            "clarifying_question": result.get("answer") if route == "clarify" else None,
            "lang": lang_hint if lang_hint in {"de", "en", "fr", "it"} else language(normalize(question)),
            "sources": sources if route == "rag" else [],
            "passage_ids": [c["id"] for c in citations] if route == "rag" else [],
            "trace": [{"stage": f"jakob_{self.pipeline}", "ms": round(ms, 1), "info": {
                "outcome": outcome, **{k: v for k, v in clef.items()},
                "flags": result.get("retrieval_flags"),
            }}],
            "outcome": outcome,
        }


def handler(engine: Engine) -> type[BaseHTTPRequestHandler]:
    name = ENGINE.get(engine.pipeline, "jakob")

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
                ok = engine.ready.is_set()
                return self._json(200 if ok else 503, {"ok": ok, "engine": name, "config": engine.config()})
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
            except Exception as exc:
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"[:500]})

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write(f"{name}: " + fmt % args + "\n")

    return H


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8203)
    ap.add_argument("--pipeline", choices=("clef-retry", "clef-direct", "baseline"), default="clef-retry")
    ap.add_argument("--env", type=Path, default=Path(__file__).resolve().parents[4] / ".env")
    args = ap.parse_args()
    load_env(args.env)
    for key, value in DEFAULTS.items():
        os.environ.setdefault(key, value)
    engine = Engine(args.pipeline)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(engine))
    print(f"jakob runtime ({args.pipeline}) on http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
