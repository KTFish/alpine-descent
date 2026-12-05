"""Reproduce Jakob's "Standard 8B" reference run on his 108 development cases (no gold evidence).

Run from his benchmark kit (stdlib only), outside git:

    cd <kit dir> && uv run --no-project --python 3.12 python <abs path>/jakob_reproduce.py \
        --out <dir outside git> [--workers 4]

Then score:  python score.py score development-labels.jsonl --predictions <out>/predictions.jsonl
LLM_API_KEY / LLM_BASE_URL come from the environment (or alpinedescent/.env via --env); the model is pinned to
apertus-v1-5-8b like the reference. answer() is called with gold=None: retrieval is his BM25 + typed facts.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.getcwd())  # the kit dir: `src` is Jakob's package

from src.answer import answer  # noqa: E402
from src.evidence import Store  # noqa: E402
from src.model import Apertus, ModelError  # noqa: E402

MODEL = "apertus-v1-5-8b"


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.strip().partition("=")
        if key in {"LLM_API_KEY", "LLM_BASE_URL"} and value:
            os.environ.setdefault(key, value.strip().strip('"'))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--db", type=Path, default=Path("fields-repaired.sqlite"))
    ap.add_argument("--questions", type=Path, default=Path("questions.jsonl"))
    ap.add_argument("--env", type=Path, default=Path(__file__).resolve().parents[4] / ".env")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    load_env(args.env)
    os.environ["LLM_NAME"] = MODEL
    model = Apertus(MODEL)
    cases = [json.loads(line) for line in args.questions.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = [c for c in cases if c.get("split", "development") == "development"]

    def one(case: dict) -> dict:
        started = time.monotonic()
        with Store.open(args.db.resolve()) as db:
            try:
                result = answer(Store(db), case["question"], model, gold=None)
            except ModelError as exc:
                result = {"outcome": "error", "answer": "", "citations": [], "error": str(exc)}
        return {
            "id": case["id"],
            "question": case["question"],
            "outcome": result["outcome"],
            "answer": result["answer"],
            "citations": result["citations"],
            "elapsed_seconds": round(time.monotonic() - started, 4),
        }

    args.out.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(one, cases))
    with (args.out / "predictions.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(rows)} cases in {time.monotonic() - t0:.1f} s -> {args.out / 'predictions.jsonl'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
