"""Teammate pipelines as selectable engines (chat UI, eval runners, Jakob's 108-case benchmark).

Each teammate pipeline runs untouched from its own git worktree as a small local HTTP service
(`engines/services/<name>_service.py`): their code all lives in a package called `src`, so it cannot share a process
with ours. This module calls such a service and maps its reply onto our `Result`.

Service contract: GET /health -> {"ok": true, "engine", "config"}; POST /answer {"question", "lang_hint"} ->
{"route", "answer", "confidence", "refusal_category", "clarifying_question", "lang", "sources": [{doc_id, label, page,
page_pdf, path}], "passage_ids": [int], "trace": [{stage, ms, info}]}. `passage_ids` is filled only by engines that
retrieve from Jakob's benchmark database (fields-repaired.sqlite), so his scorer can grade their citations natively.

Ports (override with SFS_ENGINE_<NAME>_URL): ghassen 8201, jan2 8202, jakob 8203 (Clef runtime), jan_fields 8212,
jakob_std8b 8213 (his Standard 8B baseline), amine 8204 (our pipeline before the
constraint fixes, services/alpine_service.py from a worktree at 84b8826).
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from ..core import lang as langmod
from ..core.types import Result, Source, StageTrace

DEFAULT_PORTS = {"ghassen": 8201, "jan2": 8202, "jakob": 8203, "amine": 8204, "jan_fields": 8212, "jakob_std8b": 8213,
                 "ghassen8b": 8221}
LABELS = {
    "amine": "Amine · SQL templates + Kev router + 8B claims (before the fixes)",
    "ghassen": "Ghassen · hybrid retrieval + 70B claims",
    "jan2": "Jan · Kev gate + BM25 (8B)",
    "jakob": "Jakob · Clef gate + hybrid retry (8B)",
    "jakob_std8b": "Jakob · Standard 8B (benchmark DB)",
    "ghassen8b": "Ghassen · hybrid retrieval + 8B claims",
    "jan_fields": "Jan · on Jakob's benchmark DB",
}
TIMEOUT_S = float(os.getenv("SFS_ENGINE_TIMEOUT_S", "120"))

Progress = Callable[[str, dict[str, Any]], None]


def url(name: str) -> str:
    return os.getenv(f"SFS_ENGINE_{name.upper()}_URL", f"http://127.0.0.1:{DEFAULT_PORTS[name]}").rstrip("/")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def health(name: str, timeout: float = 2.0) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(f"{url(name)}/health", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def available() -> dict[str, str]:
    """Engines whose service answers /health right now (name -> UI label)."""
    return {n: LABELS[n] for n in DEFAULT_PORTS if health(n, 0.5)}


def call(name: str, question: str, lang_hint: str | None = None) -> dict[str, Any]:
    body = json.dumps({"question": question, "lang_hint": lang_hint}).encode("utf-8")
    req = urllib.request.Request(
        f"{url(name)}/answer", data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"{name} engine failed ({exc.code}): {detail}") from exc
    except OSError as exc:
        raise RuntimeError(f"{name} engine is not running at {url(name)} ({exc})") from exc


def to_result(question: str, d: dict[str, Any], started: str, t0: float, lang_hint: str | None) -> Result:
    srcs = [
        Source(
            doc_id=str(s.get("doc_id") or s.get("path") or s.get("label") or ""),
            label=str(s.get("label") or ""),
            page=s.get("page"),
            page_pdf=s.get("page_pdf"),
            path=s.get("path"),
        )
        for s in d.get("sources") or []
    ]
    trace = [StageTrace(str(t.get("stage", "?")), float(t.get("ms", 0.0)), t.get("info") or {}) for t in d.get("trace") or []]
    trace.append(StageTrace("remote", 0.0, {"passage_ids": list(d.get("passage_ids") or [])}))
    lang = d.get("lang") or (lang_hint if lang_hint in {"de", "en", "fr", "it"} else langmod.detect(question))
    fields: dict[str, Any] = {  # untyped on purpose: teammates' confidence may be None
        "question": question,
        "lang": lang,
        "route": d.get("route") or "rag",
        "answer": d.get("answer") or "",
        "confidence": d.get("confidence"),
        "sources": srcs,
        "clarifying_question": d.get("clarifying_question"),
        "refusal_category": d.get("refusal_category"),
        "trace": trace,
        "started_at": started,
        "finished_at": _now(),
        "duration_s": round(time.perf_counter() - t0, 3),
    }
    return Result(**fields)


def passage_ids(r: Result) -> list[int]:
    for t in r.trace:
        if t.stage == "remote":
            return list(t.info.get("passage_ids") or [])
    return []


def engine(name: str) -> Callable[..., Result]:
    """An answer(question, progress=None, lang_hint=None) -> Result function for the named service."""

    def answer(question: str, progress: Progress | None = None, lang_hint: str | None = None) -> Result:
        started, t0 = _now(), time.perf_counter()
        if progress:
            progress("remote", {"engine": name})
        d = call(name, question, lang_hint)
        r = to_result(question, d, started, t0, lang_hint)
        if progress:
            for t in r.trace:
                if t.stage != "remote":
                    progress(t.stage, {"ms": t.ms})
        return r

    answer.__name__ = f"answer_{name}"
    return answer
