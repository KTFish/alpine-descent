"""Local chat UI: FastAPI + Server-Sent Events with live pipeline progress.

Run:  uv run uvicorn src.sfs_assistant.server:app --port 8000   ->  http://localhost:8000
"""

from __future__ import annotations

import json
import os
import queue
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import followup, images, label
from .config import SETTINGS
from .core.types import Result
from .engines import remote
from .pipeline import answer

app = FastAPI(title="Alpine Descent – SFS assistant")
WEB = Path(__file__).parent / "web"
app.mount("/vendor", StaticFiles(directory=WEB / "vendor"), name="vendor")  # mermaid, served locally (works offline)

# selectable in the UI: ours, and the hybrid RAG + 70B and Clef pipelines, each served untouched from its own
# checkout (engines/remote.py, engines/services/)
ENGINES: dict[str, Callable[..., Result]] = {"alpine": answer}
ENGINES.update({name: remote.engine(name) for name in remote.DEFAULT_PORTS})
images.library()  # index the SFS picture library once (file names only)
threading.Thread(target=label.warm, daemon=True).start()  # load the OCR models in the background

STAGE_LABEL = {
    "normalise": "Frage analysiert",
    "gates": "Prüfe Zuständigkeit & Produktcodes",
    "route": "Antwortweg gewählt",
    "retrieve": "Dokumente durchsucht",
    "generate": "Apertus formuliert Aussagen",
    "verify": "Aussagen gegen Quellen geprüft",
    "translate": "Aussagen in die Fragesprache übersetzt",
    "render": "Antwort fertig",
}


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (WEB / "index.html").read_text(encoding="utf-8")


@app.get("/api/engines")
def engines() -> dict[str, bool]:
    """Which engines can answer right now (the remote engines need their service running)."""
    up = remote.available()
    return {name: (name in up) if name in remote.DEFAULT_PORTS else True for name in ENGINES}


@app.get("/api/ask")
def ask(q: str, engine: str = "alpine", prev: str = "", asked: int = 0, lang: str = "") -> StreamingResponse:
    """One question. Chat only: `prev` = the previous question of this conversation, `asked` = 1 if the assistant
    asked back, `lang` = answer language for the crew-language button. The batch run uses none of these."""
    if engine not in ENGINES:
        raise HTTPException(400, f"unknown engine: {engine}")
    answer_fn = ENGINES[engine]
    typed = q
    q, followed = followup.resolve(typed, prev, bool(asked))  # visible rewrite, shown in the UI; no hidden history
    lang_hint = lang if lang in ("de", "en", "fr", "it") else None
    events: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def progress(stage: str, info: dict[str, Any]) -> None:
        safe = {k: v for k, v in info.items() if isinstance(v, (str, int, float, bool, list, type(None)))}
        events.put({"type": "progress", "stage": stage, "label": STAGE_LABEL.get(stage, stage), "info": safe})

    def run() -> None:
        try:
            r = answer_fn(q, progress=progress, lang_hint=lang_hint)
            events.put({
                "type": "result",
                "engine": engine,
                "question": q,  # the question actually answered
                "typed": typed,
                "followup": followed,  # None | reply | substrate | thickness
                "lang_hint": lang_hint,
                "lang": r.lang,
                "refusal_category": r.refusal_category,
                "answer": r.answer,
                "route": r.route,
                "confidence": r.confidence,
                "duration_s": r.duration_s,
                "sources": [s.__dict__ for s in r.sources],
                "trace": [t.__dict__ for t in r.trace],
                # SFS system pictures of the products the answer names (illustration only, not a source)
                "images": images.for_answer(q, r.answer, r.route, r.refusal_category),
            })
        except Exception as exc:  # surface errors to the UI
            events.put({"type": "error", "message": str(exc)})
        finally:
            events.put(None)

    threading.Thread(target=run, daemon=True).start()

    def stream() -> Any:
        yield f"data: {json.dumps({'type': 'progress', 'stage': 'start', 'label': 'Frage empfangen'})}\n\n"
        while True:
            ev = events.get()
            if ev is None:
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/api/label")
async def read_label(request: Request) -> dict[str, Any]:
    """Photo of a box label (raw image bytes in the body) -> recognised SFS products. Chat only."""
    data = await request.body()
    if not data or len(data) > 15_000_000:
        raise HTTPException(400, "send one photo (max 15 MB)")
    try:
        return await run_in_threadpool(label.read, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/doc")
def doc(path: str) -> FileResponse:
    """Serve a source PDF from the local dataset (local demo only)."""
    root = SETTINGS.data_dir.resolve()
    p = (root / path).resolve()
    if root not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


# Pitch page: intro film -> the live chat (same origin, so the page can add its Slides button to the chat header)
# -> slides. The film is not in the repo; SHOW_FILM points at it.
SHOW_FILM = Path(os.environ.get(
    "SHOW_FILM", r"D:\Projects\claude-code-presentation-kit\films\alpine-roof\out\alpine-roof_pitch_1080p.mp4"))


@app.get("/show", response_class=HTMLResponse)
def show() -> str:
    return (WEB / "show.html").read_text(encoding="utf-8")


app.mount("/show/slides", StaticFiles(directory=WEB / "slides"), name="slides")  # story slides that are their own page


@app.get("/show/film.mp4")
def show_film() -> FileResponse:
    if not SHOW_FILM.is_file():
        raise HTTPException(404, "no film: set SHOW_FILM")
    return FileResponse(SHOW_FILM, media_type="video/mp4")


# ---------- batch page (/batch): upload a question file (xlsx / xls / csv / json / jsonl / xml), the same runner as
# `python -m src.sfs_assistant.batch` answers it with real timestamps, the page polls the progress and offers the
# answer file. Kept off the chat on purpose (only linked from the "…" menu). Jobs live in memory; files in derived/.
BATCH_JOBS: dict[str, dict[str, Any]] = {}
BATCH_EXT = {".xlsx", ".xls", ".csv", ".json", ".jsonl", ".xml"}


@app.get("/batch", response_class=HTMLResponse)
def batch_page() -> str:
    return (WEB / "batch.html").read_text(encoding="utf-8")


@app.post("/api/batch")
async def batch_start(request: Request, name: str, engine: str = "") -> dict[str, Any]:
    import re as _re
    import uuid
    from datetime import datetime

    from . import batch as batch_mod

    engine = engine or os.environ.get("BATCH_ENGINE", "hybrid70b")  # the page sends the engine picked there
    if engine not in ENGINES:
        raise HTTPException(400, f"unbekannte Engine: {engine}")
    if engine in remote.DEFAULT_PORTS and engine not in remote.available():
        raise HTTPException(400, f"Engine {engine} läuft gerade nicht")
    ext = Path(name).suffix.lower()
    if ext not in BATCH_EXT:
        raise HTTPException(400, f"Dateityp {ext or '?'} nicht unterstützt: xlsx, xls, csv, json, jsonl, xml")
    body = await request.body()
    if not body or len(body) > 20_000_000:
        raise HTTPException(400, "leere oder zu grosse Datei")
    job = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    run_dir = SETTINGS.derived_dir / "runs" / f"web_{job}"
    run_dir.mkdir(parents=True, exist_ok=True)
    stem = _re.sub(r"[^\w\-]+", "_", Path(name).stem)[:60] or "questions"
    inp = run_dir / f"{stem}{ext}"
    inp.write_bytes(body)
    try:
        records = batch_mod.read_input(inp)
        q_col, _, _ = batch_mod.detect_columns(records)
        total = sum(1 for r in records if batch_mod._cell_str(r.get(q_col)))
    except Exception as exc:  # unreadable file: tell the user, keep nothing running
        raise HTTPException(400, f"Datei nicht lesbar: {exc}") from exc
    if not total:
        raise HTTPException(400, "keine Fragen in der Datei gefunden")
    state: dict[str, Any] = {"total": total, "question_col": q_col, "dir": run_dir, "done": False, "error": None,
                             "meta": None, "engine": engine}
    BATCH_JOBS[job] = state

    def run() -> None:
        try:
            # "pipeline" turns on the runner's response cache, which holds answers of the default engine only
            label = "pipeline" if engine == "alpine" else engine
            state["meta"] = batch_mod.run_batch(inp, run_dir, answer_fn=ENGINES[engine], label=label, quiet=True,
                                                warmup=False)
        except BaseException as exc:  # noqa: BLE001  (SystemExit from the runner included)
            state["error"] = str(exc) or type(exc).__name__
        finally:
            state["done"] = True

    threading.Thread(target=run, daemon=True).start()
    return {"job": job, "total": total, "question_col": q_col, "engine": engine}


@app.get("/api/batch/{job}")
def batch_status(job: str) -> dict[str, Any]:
    st = BATCH_JOBS.get(job)
    if not st:
        raise HTTPException(404, "unbekannter Auftrag")
    rows = []
    tp = st["dir"] / "trace.jsonl"
    if tp.is_file():
        for line in tp.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            rows.append({k: d.get(k) for k in ("id", "question", "answer", "sources", "confidence", "route",
                                                "started_at", "finished_at", "duration_s", "error")})
    summary = (st["meta"] or {}).get("summary")
    return {"total": st["total"], "done": st["done"], "error": st["error"], "rows": rows, "summary": summary,
            "files": bool(st["meta"])}


@app.get("/api/batch/{job}/download")
def batch_download(job: str, fmt: str = "xlsx") -> FileResponse:
    st = BATCH_JOBS.get(job)
    if not st or not st["meta"]:
        raise HTTPException(404, "noch nicht fertig")
    p = Path(st["meta"]["outputs"]["json" if fmt == "json" else "xlsx"])
    return FileResponse(p, filename=p.name)
