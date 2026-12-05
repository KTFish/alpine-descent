"""Jan's retrieval baseline as a selectable engine in the chat UI (and the eval).

`gate.py`, `doc_mapper.py` and `rag.py` are copies of Jan's files from branch `feat/retrieval-baseline` @ 519456c with
only their imports changed (data paths come from `paths.py`). `answer()` runs the same steps as
`rag.answer_query(use_gate=True)`: two-stage filter gate, BM25 over Catalogues + Product Sheets restricted to the gate's
folders, top 5 excerpts to Apertus-8B at temperature 0. It runs them one at a time so the UI can show progress, and
maps the output onto our `Result`. Two display-only changes: his `[file p.N]` citations become `(file name, p. N)` so
the UI can link them, and there is no confidence (his engine has none), so `confidence` is None.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openai.types.chat import ChatCompletionMessageParam

from ...core import lang as langmod
from ...core.types import Result, Source, StageTrace
from . import rag
from .gate import classify_query, create_client

MODEL = "apertus-v1-5-8b"  # as in his design doc (the team .env sets 70B for our engine)
TOP_K = 5  # his default

_CITE = re.compile(r"\[([^\[\]]+?) p\.\s?(\d+)\]")
_chunks: list[rag.Chunk] | None = None
_lock = threading.Lock()

Progress = Callable[[str, dict[str, Any]], None]


def chunks(progress: Progress | None = None) -> list[rag.Chunk]:
    """His BM25 chunk cache (built from the PDFs on first use, then loaded from SETTINGS.derived_dir/jan/)."""
    global _chunks
    if _chunks is None:
        with _lock:
            if _chunks is None:
                if progress:
                    progress("index", {})
                _chunks = rag.build_or_load_chunks()
    return _chunks


def warm() -> None:
    """Load (or build) the chunk cache in the background so the first question does not wait for it."""
    threading.Thread(target=chunks, daemon=True).start()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _label(file: str, page: int) -> str:
    return f"{Path(file).stem}, p. {page}"


def answer(question: str, progress: Progress | None = None, lang_hint: str | None = None) -> Result:
    started, t_start = _now(), time.perf_counter()
    trace: list[StageTrace] = []

    def stage(name: str, t0: float, **info: Any) -> None:
        trace.append(StageTrace(name, round((time.perf_counter() - t0) * 1000, 1), info))
        if progress:
            progress(name, info)

    q_lang = lang_hint if lang_hint in {"de", "en", "fr", "it"} else langmod.detect(question)  # for the UI only

    def done(route: str, text: str, sources: list[Source], refusal: str | None = None) -> Result:
        # untyped on purpose: his reason categories differ from ours, and his engine reports no confidence (None)
        fields: dict[str, Any] = {
            "question": question,
            "lang": q_lang,
            "route": route,
            "answer": text,
            "confidence": None,
            "sources": sources,
            "refusal_category": refusal,
            "trace": trace,
            "started_at": started,
            "finished_at": _now(),
            "duration_s": round(time.perf_counter() - t_start, 3),
        }
        return Result(**fields)

    corpus = chunks(progress)
    client = create_client(timeout=rag.DEFAULT_GENERATION_TIMEOUT, max_retries=1)

    # 1. two-stage filter gate (Stage 1 scope/sufficiency, Stage 2 document routing), both Apertus-8B tool calls
    t0 = time.perf_counter()
    g = classify_query(question, client=client, model=MODEL)
    stage(
        "filter_gate",
        t0,
        decision=g.decision,
        reason=g.reason_category,
        failed=g.failed_questions,
        fallback=g.fallback_triggered,
        tags=(g.tags.model_dump(exclude={"identifiers"}) if g.tags else None),
        codes=(g.tags.identifiers.product_codes if g.tags else []),
        mapped_paths=g.mapped_paths,
        resolved_files=len(g.resolved_files),
    )
    if g.decision in ("reject", "clarify"):
        verb = "rejected" if g.decision == "reject" else "flagged for clarification"
        t0 = time.perf_counter()
        text = f"Query {verb} by filter gate (reason: {g.reason_category})."  # his wording (rag.answer_query)
        stage("cite", t0)
        return done(
            "refuse" if g.decision == "reject" else "clarify",
            text,
            [],
            g.reason_category if g.decision == "reject" else None,
        )

    # 2. BM25 over his index, masked to the gate's files / folders
    t0 = time.perf_counter()
    allowed = g.resolved_files or g.mapped_paths
    top, candidates, fallback = rag.retrieve(question, corpus, top_k=TOP_K, allowed_prefixes=allowed)
    stage("bm25", t0, candidates=candidates, fallback=fallback, top=[f"{c.file} p.{c.page}" for c in top])
    if not top:
        t0 = time.perf_counter()
        stage("cite", t0)
        return done("refuse", "No relevant excerpts found in the indexed documents.", [], "not_documented")

    # 3. cited answer from the top excerpts (his prompt and message layout)
    t0 = time.perf_counter()
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": rag.RAG_SYSTEM_PROMPT},
        {"role": "user", "content": f"Context:\n{rag._format_context(top)}\n\nQuestion:\n{question}"},
    ]
    resp = client.chat.completions.create(
        model=MODEL, messages=messages, temperature=0, timeout=rag.DEFAULT_GENERATION_TIMEOUT
    )
    raw = ((resp.choices[0].message.content if resp.choices else "") or "").strip()
    stage("generate8b", t0, chars=len(raw))

    # 4. display: link his [file p.N] citations to the excerpts he was given
    t0 = time.perf_counter()
    by_key = {(c.file, c.page): c for c in top}
    sources: list[Source] = []

    def link(m: re.Match[str]) -> str:
        file, page = m.group(1).strip(), int(m.group(2))
        if (file, page) not in by_key:
            return m.group(0)  # cites something it was not given: leave it as he wrote it
        label = _label(file, page)
        if all(s.label != label for s in sources):
            sources.append(Source(doc_id=file, label=label, page=page, page_pdf=page, path=file))
        return f"({label})"

    text = _CITE.sub(link, raw)
    stage("cite", t0, cited=len(sources), unlinked=len(_CITE.findall(text)))
    return done("rag", text, sources)
