"""Our own pipeline at an earlier commit, served as an engine next to the final one (engines/remote.py contract).

    cd ../wt-amine && uv run --project . python <abs path>/alpine_service.py --port 8204

Run from a git worktree of this repo (e.g. `git worktree add ../wt-amine 84b8826`, the commit before the constraint
fixes from Jakob's benchmark): `src.sfs_assistant` is then imported from that worktree, so the chat can show the
version before and after side by side. The worktree needs its own .env (LLM_* keys) and reads the same
../data/derived/sfs.db.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

sys.path.insert(0, os.getcwd())  # the worktree root: `src.sfs_assistant` is that commit's code

from src.sfs_assistant.pipeline import answer as run  # noqa: E402

COMMIT = os.popen("git rev-parse --short HEAD").read().strip()


def answer(question: str, lang_hint: str | None) -> dict[str, Any]:
    r = run(question)
    d = dataclasses.asdict(r)
    return {
        "route": d.get("route"),
        "answer": d.get("answer") or "",
        "confidence": d.get("confidence"),
        "refusal_category": d.get("refusal_category"),
        "clarifying_question": d.get("clarifying_question"),
        "lang": d.get("lang"),
        "sources": [{k: s.get(k) for k in ("doc_id", "label", "page", "page_pdf", "path")} for s in d.get("sources") or []],
        "passage_ids": [],
        "trace": [{"stage": t["stage"], "ms": t["ms"], "info": {}} for t in d.get("trace") or []],
    }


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
            return self._json(200, {"ok": True, "engine": "amine", "config": {"commit": COMMIT, "cwd": os.getcwd()}})
        return self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") != "/answer":
            return self._json(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            q = str(body.get("question") or "").strip()
            if not q:
                return self._json(400, {"error": "question missing"})
            return self._json(200, answer(q, body.get("lang_hint")))
        except Exception as exc:
            traceback.print_exc()
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"[:500]})

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[amine] " + fmt % args + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8204)
    args = ap.parse_args()
    print(f"amine engine @ {COMMIT} on :{args.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
