"""Run the Kev-8B + BM25 RAG pipeline on Jacob's Revision 3 development benchmark."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from rank_bm25 import BM25Okapi

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.gate import create_client, get_llm_model  # noqa: E402
from src.kev_gate import classify_query_kev  # noqa: E402
from src.rag import (  # noqa: E402
    _EXACT_ID_RE,
    DEFAULT_GENERATION_TIMEOUT,
    DEFAULT_KEV_ALPHA,
    RAG_SYSTEM_PROMPT,
    Chunk,
    _build_length_verification_note,
    _matches_any_prefix,
    tokenize,
)

_ABSTAIN_PHRASES = (
    "do not contain",
    "does not contain",
    "not stated",
    "not explicitly listed",
    "nicht enthalten",
    "keine angaben",
    "keine informationen",
    "nicht angegeben",
    "non contengono",
    "ne contiennent pas",
    "cannot be determined",
    "insufficient",
)


def _load_store_class(kit_dir: Path) -> Any:
    evidence_path = kit_dir / "src" / "evidence.py"
    spec = importlib.util.spec_from_file_location("kit_evidence", evidence_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {evidence_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Store


def _format_header(source: dict[str, Any]) -> str:
    path = source["path"]
    if source.get("page") is not None:
        return f"[{path} p.{source['page']}]"
    if source.get("sheet"):
        cells = f" {source['cells']}" if source.get("cells") else ""
        return f"[{path} {source['sheet']}{cells}]"
    return f"[{path}]"


def _is_abstention(answer: str) -> bool:
    lowered = answer.lower()
    return any(phrase in lowered for phrase in _ABSTAIN_PHRASES)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Kev + BM25 RAG on Revision 3 questions.")
    parser.add_argument("--kit-dir", type=Path, required=True, help="Extracted development kit directory.")
    parser.add_argument("--db", type=Path, required=True, help="Path to fields-final.sqlite.")
    parser.add_argument("--out", type=Path, required=True, help="Output predictions.jsonl path.")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--alpha", type=float, default=DEFAULT_KEV_ALPHA)
    parser.add_argument("--tau", type=float, default=0.5)
    parser.add_argument("--no-gate", action="store_true", help="Disable Kev gate (baseline BM25).")
    parser.add_argument("--no-heuristics", action="store_true", help="Disable Product Sheets / exact-ID heuristics.")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)

    Store = _load_store_class(args.kit_dir)
    questions_path = args.kit_dir / "questions.jsonl"
    questions = [json.loads(line) for line in questions_path.open(encoding="utf-8") if line.strip()]
    if args.limit is not None:
        questions = questions[: args.limit]

    t_load = time.perf_counter()
    passages: list[dict[str, Any]] = []
    with Store.open(args.db) as conn:
        store = Store(conn)
        rows = conn.execute(
            "SELECT e.id, d.path, e.page, e.sheet, e.cells, e.headers, e.excerpt "
            "FROM evidence e JOIN document d ON d.id = e.document_id "
            "ORDER BY e.id"
        ).fetchall()
        for pid, path, page, sheet, cells, headers, excerpt in rows:
            source = store.source(pid)
            header_str = (headers or "").strip()
            excerpt_str = (excerpt or "").strip()
            text = f"{header_str}\n{excerpt_str}" if header_str else excerpt_str
            passages.append(
                {
                    "id": pid,
                    "path": path,
                    "page": page if page is not None else 1,
                    "text": text,
                    "source": source,
                    "tag": _format_header(source),
                    "chunk": Chunk(file=path, page=page if page is not None else 1, text=text),
                }
            )
    tokenized_docs = [tokenize(p["text"]) for p in passages]
    bm25 = BM25Okapi(tokenized_docs)
    print(f"Indexed {len(passages)} passages in {time.perf_counter() - t_load:.2f}s", flush=True)

    client = create_client(timeout=DEFAULT_GENERATION_TIMEOUT, max_retries=1)
    model = get_llm_model()
    use_heuristics = not args.no_heuristics

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as out_f:
        for idx_q, item in enumerate(questions, start=1):
            qid = item["id"]
            query = item["question"]
            t0 = time.perf_counter()

            scope_weights: dict[str, float] | None = None
            if not args.no_gate:
                gate_res = classify_query_kev(query, tau=args.tau)
                if gate_res.decision == "reject":
                    elapsed = time.perf_counter() - t0
                    record = {
                        "case_id": qid,
                        "result": {
                            "id": qid,
                            "question": query,
                            "outcome": "insufficient_evidence",
                            "answer": f"Query rejected by filter gate (reason: {gate_res.reason_category}).",
                            "citations": [],
                            "elapsed_seconds": round(elapsed, 4),
                        },
                        "trace": {"bm25_sources": []},
                    }
                    out_f.write(json.dumps(record, ensure_ascii=False) + "\n")
                    print(f"[{idx_q}/{len(questions)}] {qid} -> reject ({gate_res.reason_category}) {elapsed:.2f}s", flush=True)
                    continue
                if gate_res.decision == "clarify":
                    elapsed = time.perf_counter() - t0
                    record = {
                        "case_id": qid,
                        "result": {
                            "id": qid,
                            "question": query,
                            "outcome": "clarification",
                            "answer": f"Query flagged for clarification by filter gate (reason: {gate_res.reason_category}).",
                            "citations": [],
                            "elapsed_seconds": round(elapsed, 4),
                        },
                        "trace": {"bm25_sources": []},
                    }
                    out_f.write(json.dumps(record, ensure_ascii=False) + "\n")
                    print(f"[{idx_q}/{len(questions)}] {qid} -> clarify ({gate_res.reason_category}) {elapsed:.2f}s", flush=True)
                    continue
                scope_weights = gate_res.scope_weights

            raw_scores = bm25.get_scores(tokenize(query))
            if scope_weights:
                weight_items = list(scope_weights.items())
                scores = [
                    float(raw_scores[i])
                    * (
                        1.0
                        + args.alpha
                        * max((w for k, w in weight_items if _matches_any_prefix(passages[i]["path"], [k])), default=0.0)
                    )
                    for i in range(len(passages))
                ]
            else:
                scores = [float(s) for s in raw_scores]

            if not use_heuristics:
                ranked = sorted(range(len(passages)), key=lambda i: scores[i], reverse=True)[: args.top_k]
            else:
                exact_ids = _EXACT_ID_RE.findall(query)
                if exact_ids:
                    pats = [re.compile(rf"\b{re.escape(val)}\b") for val in exact_ids]
                    exact_set = {i for i, p in enumerate(passages) if any(pat.search(p["text"]) for pat in pats)}
                    ranked = sorted(
                        range(len(passages)),
                        key=lambda i: (i in exact_set, passages[i]["path"].startswith("Product Sheets/"), scores[i]),
                        reverse=True,
                    )[: args.top_k]
                else:
                    ranked = sorted(
                        range(len(passages)),
                        key=lambda i: (passages[i]["path"].startswith("Product Sheets/") and scores[i] > 0.0, scores[i]),
                        reverse=True,
                    )[: args.top_k]

            top_items = [passages[i] for i in ranked]
            top_chunks = [p["chunk"] for p in top_items]
            context = "\n\n".join(f"{p['tag']}\n{p['text']}" for p in top_items)
            note = _build_length_verification_note(query, top_chunks)
            user_content = f"Context:\n{context}"
            if note:
                user_content += f"\n\n{note}"
            user_content += f"\n\nQuestion:\n{query}"

            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": RAG_SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                temperature=0,
                timeout=DEFAULT_GENERATION_TIMEOUT,
            )
            choices = getattr(resp, "choices", None) or []
            answer = (choices[0].message.content or "").strip() if choices else ""

            cited_sources: list[dict[str, Any]] = []
            seen_ids: set[int] = set()
            for p in top_items:
                if p["tag"] in answer and p["id"] not in seen_ids:
                    cited_sources.append(p["source"])
                    seen_ids.add(p["id"])

            if _is_abstention(answer):
                outcome = "insufficient_evidence"
                cited_sources = []
            else:
                outcome = "answer"

            elapsed = time.perf_counter() - t0
            record = {
                "case_id": qid,
                "result": {
                    "id": qid,
                    "question": query,
                    "outcome": outcome,
                    "answer": answer,
                    "citations": cited_sources,
                    "elapsed_seconds": round(elapsed, 4),
                },
                "trace": {
                    "bm25_sources": [p["source"] for p in top_items],
                },
            }
            out_f.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"[{idx_q}/{len(questions)}] {qid} -> {outcome} (cites={len(cited_sources)}) {elapsed:.2f}s", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
