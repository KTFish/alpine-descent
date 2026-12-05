"""Run any engine over Jakob's 108-case development benchmark and score it with his scorer.

    uv run python -m scripts.bench_jakob --engine alpine|ghassen|jan2|jan_fields|jakob [--limit N]
        [--kit ../data/derived/teammates/jakob/kit] [--out ../data/derived/teammates/runs]

Kit: release `team-benchmark-rev3-repaired-r1` (questions, labels, fields-repaired.sqlite, score.py), extracted
outside git. Predictions follow the kit README: id, question, outcome, answer, citations, elapsed_seconds.

Outcome: route template/rag -> "answer", clarify -> "clarification", refuse -> "insufficient_evidence"; an answer
with a refusal_category (our sourced "not documented: ... lists X, not Y" trap answers) -> "insufficient_evidence",
the same rule as our own scorer (eval/scorer.py response_kind).

Citations: engines that retrieve from fields-repaired.sqlite (jakob, jan_fields) return the passage ids they cite;
those are passed through unchanged. Every other engine cites (document, physical page) from its own index, so each
cited page is mapped to ONE passage of that page in Jakob's database: the passage whose excerpt shares the most
numbers/codes with the answer (ties: lowest id). This mapping is lossy (a page can hold several passages, and a
document missing from his index cannot be cited), so for those engines outcome and core-answer accuracy compare
fairly, while grounded-core and strict pass are a lower bound.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[1]
KIT = REPO.parent / "data" / "derived" / "teammates" / "jakob" / "kit"
OUT = REPO.parent / "data" / "derived" / "teammates" / "runs"
OUTCOME = {"template": "answer", "rag": "answer", "clarify": "clarification", "refuse": "insufficient_evidence"}
TOKEN = re.compile(r"[A-Za-z]*\d[\w.,/-]*")


def answer_fn_for(engine: str):
    if engine == "alpine":
        from src.sfs_assistant.pipeline import answer

        return answer
    from src.sfs_assistant.engines import remote

    return remote.engine(engine)


def tokens(text: str) -> set[str]:
    return {t.strip(".,").lower() for t in TOKEN.findall(text or "") if len(t.strip(".,")) >= 2}


class Mapper:
    def __init__(self, db: Path) -> None:
        self.db = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
        self.by_name: dict[str, list[int]] = {}
        for doc_id, path in self.db.execute("SELECT id, path FROM document"):
            self.by_name.setdefault(PurePosixPath(path).name.lower(), []).append(doc_id)

    def source(self, eid: int) -> dict | None:
        row = self.db.execute(
            "SELECT e.id,d.title,d.revision,d.language,d.path,d.sha256,e.section,e.page,e.sheet,e.cells "
            "FROM evidence e JOIN document d ON d.id=e.document_id WHERE e.id=?",
            (eid,),
        ).fetchone()
        if not row:
            return None
        keys = ("id", "title", "revision", "language", "path", "sha256", "section", "page", "sheet", "cells")
        return {k: v for k, v in zip(keys, row, strict=True) if v is not None}

    def page_passage(self, path: str | None, page: int | None, answer: str) -> int | None:
        if not path or not page:
            return None
        docs = self.by_name.get(PurePosixPath(path.replace("\\", "/")).name.lower())
        if not docs:
            return None
        rows = self.db.execute(
            f"SELECT id, excerpt FROM evidence WHERE page=? AND document_id IN ({','.join('?' * len(docs))}) "
            "ORDER BY id",
            (page, *docs),
        ).fetchall()
        if not rows:
            return None
        want = tokens(answer)
        return max(rows, key=lambda r: (len(want & tokens(r[1])), -r[0]))[0]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--kit", type=Path, default=KIT)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--tag", default="")
    a = ap.parse_args()

    from src.sfs_assistant.engines import remote

    questions = [json.loads(x) for x in (a.kit / "questions.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    labels = {json.loads(x)["id"] for x in (a.kit / "development-labels.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()}
    questions = [q for q in questions if q["id"] in labels]
    if a.limit:
        questions = questions[: a.limit]
    answer = answer_fn_for(a.engine)
    mapper = Mapper(a.kit / "fields-repaired.sqlite")
    a.out.mkdir(parents=True, exist_ok=True)
    stem = f"jakob108_{a.engine}{('_' + a.tag) if a.tag else ''}_{datetime.now():%Y%m%d_%H%M%S}"
    pred_path = a.out / f"{stem}.predictions.jsonl"
    mapped = native = unmapped = 0
    route_path = a.out / f"{stem}.routes.jsonl"  # engine route per case, kept out of the kit's prediction format
    with pred_path.open("w", encoding="utf-8") as f, route_path.open("w", encoding="utf-8") as routes:
        for i, q in enumerate(questions, 1):
            t0 = time.perf_counter()
            try:
                r = answer(q["question"])
                err = None
            except Exception as exc:  # an engine error is scored as outcome "error", not dropped
                r, err = None, f"{type(exc).__name__}: {exc}"[:300]
            dt = time.perf_counter() - t0
            if r is None:
                row = {"id": q["id"], "question": q["question"], "outcome": "error", "answer": err or "",
                       "citations": [], "elapsed_seconds": round(dt, 3)}
            else:
                ids = remote.passage_ids(r)
                if ids:
                    native += len(ids)
                else:
                    for s in r.sources:
                        pid = mapper.page_passage(s.path or s.doc_id, s.page_pdf or s.page, r.answer)
                        if pid is None:
                            unmapped += 1
                        else:
                            mapped += 1
                            ids.append(pid)
                cites = [c for c in (mapper.source(pid) for pid in dict.fromkeys(ids)) if c]
                outcome = OUTCOME.get(r.route, "answer")
                if outcome == "answer" and r.refusal_category:  # a sourced "not documented" (trap) is an abstention
                    outcome = "insufficient_evidence"
                row = {"id": q["id"], "question": q["question"], "outcome": outcome, "answer": r.answer or "",
                       "citations": cites if outcome in ("answer", "sourced_correction") else [],
                       "elapsed_seconds": round(dt, 3)}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            routes.write(json.dumps({"id": q["id"], "route": r.route if r is not None else "error"}) + "\n")
            print(f"[{i:3}/{len(questions)}] {q['id']:<8} {row['outcome']:<22} cites={len(row['citations'])} {dt:5.1f}s")
    print(f"citations: native {native}, mapped {mapped}, unmappable {unmapped}")
    if a.limit:
        print(f"--limit run: not scored (the scorer needs all cases). wrote {pred_path}")
        return 0
    summary = a.out / f"{stem}.summary.json"
    cmd = ["uv", "run", "--no-project", "--python", "3.12", "python", "score.py", "score",
           "development-labels.jsonl", "--predictions", str(pred_path.resolve())]
    res = subprocess.run(cmd, cwd=a.kit, capture_output=True, text=True, encoding="utf-8")
    if res.returncode != 0:
        print(res.stderr[-3000:])
        return 1
    summary.write_text(res.stdout, encoding="utf-8")
    m = json.loads(res.stdout)
    m = m.get("development", m.get("metrics", m))
    keys = ("outcome_accuracy", "core_answer_accuracy", "grounded_core_accuracy", "strict_pass",
            "unsupported_answer_rate", "needless_refusal_rate", "latency_seconds")
    for k in keys:
        if k in m:
            print(f"{k:<26} {json.dumps(m[k])}")
    print(f"wrote {pred_path}\n      {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
