"""Retrieval-only benchmark: is the gold page in our top k? Same gold file and metric as the hybrid pipeline's
feat/retrieval
(eval/retrieval_gold_dev.jsonl: 15 practice questions, file + pages), so the two retrievers compare like for like.

    uv run python -m scripts.bench_retrieval --gold ../data/derived/bench/hybrid/retrieval_gold_dev.jsonl
Counts a hit when any gold (file, page) pair is among the first k pages (page = printed page for the catalogue,
PDF page otherwise; both are checked).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.sfs_assistant.eval.datasets import load_sets
from src.sfs_assistant.gates import premise
from src.sfs_assistant.paths import rag
from src.sfs_assistant.retrieval import search


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", default="../data/derived/bench/hybrid/retrieval_gold_dev.jsonl")
    ap.add_argument("--k", default="8,20")
    a = ap.parse_args()
    ks = [int(x) for x in a.k.split(",")]
    gold = [json.loads(line) for line in Path(a.gold).read_text(encoding="utf-8").splitlines() if line.strip()]
    qs = {it.id: it for it in load_sets(["train", "extra"])}
    hits = {k: 0 for k in ks}
    mrr = 0.0
    for g in gold:
        it = qs[g["id"]]
        pr = premise.check(it.question)
        en = rag.rewrite_en(it.question) if it.lang != "en" else None
        items, _ = search.search(it.question, en, pr.resolved, k=max(ks))
        want = {(x["file"], p) for x in g["gold"] for p in x["pages"]}
        rank = None
        for i, ev in enumerate(items):
            s = ev.source
            if any((s.path == f and p in (s.page, s.page_pdf)) for f, p in want):
                rank = i + 1
                break
        for k in ks:
            hits[k] += rank is not None and rank <= k
        mrr += 1 / rank if rank else 0
        print(f"{g['id']:<7} rank={rank} | top3: {[ev.source.label for ev in items[:3]]}")
    n = len(gold)
    print("\n" + " ".join(f"hit@{k} {hits[k]}/{n}" for k in ks) + f"  MRR {mrr / n:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
