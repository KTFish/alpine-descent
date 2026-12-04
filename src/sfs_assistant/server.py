"""Local chat UI: FastAPI + Server-Sent Events with live pipeline progress.

Run:  uv run uvicorn src.sfs_assistant.server:app --port 8000   ->  http://localhost:8000
"""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import SETTINGS
from .pipeline import answer

app = FastAPI(title="Alpine Descent – SFS assistant")
WEB = Path(__file__).parent / "web"
app.mount("/vendor", StaticFiles(directory=WEB / "vendor"), name="vendor")  # mermaid, served locally (works offline)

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


@app.get("/api/ask")
def ask(q: str) -> StreamingResponse:
    events: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def progress(stage: str, info: dict[str, Any]) -> None:
        safe = {k: v for k, v in info.items() if isinstance(v, (str, int, float, bool, list, type(None)))}
        events.put({"type": "progress", "stage": stage, "label": STAGE_LABEL.get(stage, stage), "info": safe})

    def run() -> None:
        try:
            r = answer(q, progress=progress)
            events.put({
                "type": "result",
                "answer": r.answer,
                "route": r.route,
                "confidence": r.confidence,
                "duration_s": r.duration_s,
                "sources": [s.__dict__ for s in r.sources],
                "trace": [t.__dict__ for t in r.trace],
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


@app.get("/doc")
def doc(path: str) -> FileResponse:
    """Serve a source PDF from the local dataset (local demo only)."""
    root = SETTINGS.data_dir.resolve()
    p = (root / path).resolve()
    if root not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)
