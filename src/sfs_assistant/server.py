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
from .engines.jan import engine as jan_engine
from .engines import remote
from .pipeline import answer

app = FastAPI(title="Alpine Descent – SFS assistant")
WEB = Path(__file__).parent / "web"
app.mount("/vendor", StaticFiles(directory=WEB / "vendor"), name="vendor")  # mermaid, served locally (works offline)

# selectable in the UI: ours, Jan's first BM25 + Apertus-8B baseline (engines/jan), and the teammates' current
# pipelines, each served untouched from its own worktree (engines/remote.py, engines/services/)
ENGINES: dict[str, Callable[..., Result]] = {"alpine": answer, "jan": jan_engine.answer}
ENGINES.update({name: remote.engine(name) for name in ("amine", "ghassen", "ghassen8b", "jan2", "jan_fields", "jakob", "jakob_std8b")})
jan_engine.warm()  # load his BM25 chunk cache in the background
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
    """Which engines can answer right now (the teammate engines need their service running)."""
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
