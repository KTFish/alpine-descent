"""Human review mode for the local UI: run prompt sets one by one and record a verdict per answer.

Run (replaces the plain chat server, same app plus these routes):
    uv run uvicorn src.sfs_assistant.review:app --port 8010   ->  http://localhost:8010/review

Prompt sets and feedback live OUTSIDE the repo (they contain product codes and answers quoted from SFS documents):
    <data_dir>/../derived/review/prompts/<set>.jsonl   one {"id", "q", ...hints} per line
    <data_dir>/../derived/review/feedback.jsonl        append-only; the latest line per (set, id) wins
Verdicts map onto the eval scorer's outcomes, so a reviewed set gives a score with the same weights
(correct +1, false positive -3, needless refusal/clarify -0.5).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .server import WEB, app

REPO = Path(__file__).resolve().parents[2]
REVIEW = (REPO.parent / "data" / "derived" / "review").resolve()
PROMPTS = REVIEW / "prompts"
FEEDBACK = REVIEW / "feedback.jsonl"
_lock = threading.Lock()

# verdict -> (scorer outcome, points); "unsure" is not counted
VERDICTS: dict[str, tuple[str, float | None]] = {
    "correct": ("correct", 1.0),
    "partial": ("partial", 0.5),
    "wrong": ("false_positive", -3.0),           # confident and wrong
    "should_refuse": ("false_positive", -3.0),   # answered, but the documents do not say it
    "should_ask": ("clarify_missing", -0.5),     # answered/refused, but should have asked back
    "needless_refusal": ("needless_refusal", -0.5),
    "needless_clarify": ("needless_clarify", -0.5),
    "unsure": ("unsure", None),
}


def _code_stamp() -> str:
    """HEAD + hash of the uncommitted diff + server start: verdicts are only comparable at one stamp."""
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True,
                              timeout=5).stdout.strip()
        diff = subprocess.run(["git", "diff", "HEAD"], cwd=REPO, capture_output=True, timeout=10).stdout
        dirty = hashlib.sha1(diff).hexdigest()[:7] if diff else "clean"
    except Exception:  # noqa: BLE001 (git missing: still serve)
        head, dirty = "?", "?"
    return f"{head}+{dirty}@{datetime.now().astimezone().strftime('%H:%M')}"


STAMP = _code_stamp()
router = APIRouter()


class Feedback(BaseModel):
    set: str
    id: str
    q: str
    verdict: str
    source_wrong: bool = False
    gateway_issue: bool = False
    note: str = ""
    ideal: str = ""
    answer: str = ""
    route: str | None = None
    confidence: str | None = None
    refusal_category: str | None = None
    duration_s: float | None = None
    sources: list[str] = []


class CustomSet(BaseModel):
    name: str
    text: str


def _read_jsonl(p: Path) -> list[dict[str, Any]]:
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def _latest_feedback() -> dict[tuple[str, str], dict[str, Any]]:
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for r in _read_jsonl(FEEDBACK):
        latest[(r.get("set", ""), r.get("id", ""))] = r
    return latest


def _safe_name(name: str) -> str:
    n = "".join(c for c in name if c.isalnum() or c in "-_")[:40]
    if not n:
        raise HTTPException(400, "bad set name")
    return n


@router.get("/review", response_class=HTMLResponse)
def review_page() -> str:
    return (WEB / "review.html").read_text(encoding="utf-8")


@router.get("/api/review/meta")
def meta() -> dict[str, Any]:
    sets = []
    fb = _latest_feedback()
    for p in sorted(PROMPTS.glob("*.jsonl")):
        rows = _read_jsonl(p)
        done = sum(1 for r in rows if (p.stem, r.get("id", "")) in fb)
        sets.append({"name": p.stem, "count": len(rows), "reviewed": done})
    return {"stamp": STAMP, "sets": sets, "verdicts": {k: v[1] for k, v in VERDICTS.items()},
            "feedback_file": str(FEEDBACK)}


@router.get("/api/review/prompts")
def prompts(set: str) -> dict[str, Any]:  # noqa: A002 (query name)
    p = PROMPTS / f"{_safe_name(set)}.jsonl"
    if not p.is_file():
        raise HTTPException(404, "unknown set")
    fb = _latest_feedback()
    rows = _read_jsonl(p)
    for r in rows:
        r["feedback"] = fb.get((p.stem, r.get("id", "")))
    return {"set": p.stem, "prompts": rows}


@router.post("/api/review/feedback")
def feedback(f: Feedback) -> dict[str, Any]:
    if f.verdict not in VERDICTS:
        raise HTTPException(400, "unknown verdict")
    rec = f.model_dump()
    rec["outcome"], rec["points"] = VERDICTS[f.verdict]
    rec["stamp"] = STAMP
    rec["at"] = datetime.now(UTC).isoformat(timespec="seconds")
    REVIEW.mkdir(parents=True, exist_ok=True)
    with _lock, FEEDBACK.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"ok": True, "stamp": STAMP}


@router.post("/api/review/custom")
def custom(c: CustomSet) -> dict[str, Any]:
    """Pasted prompts (one per line) become their own set: custom_<name>."""
    name = "custom_" + _safe_name(c.name)
    lines = [x.strip() for x in c.text.splitlines() if x.strip()]
    if not lines:
        raise HTTPException(400, "no prompts")
    PROMPTS.mkdir(parents=True, exist_ok=True)
    p = PROMPTS / f"{name}.jsonl"
    old = _read_jsonl(p)
    seen = {r["q"] for r in old}
    n = len(old)
    with p.open("a", encoding="utf-8") as fh:
        for q in lines:
            if q in seen:
                continue
            n += 1
            seen.add(q)
            fh.write(json.dumps({"id": f"C-{n:03d}", "q": q, "intent": "own prompt"}, ensure_ascii=False) + "\n")
    return {"set": name, "count": n}


app.include_router(router)
