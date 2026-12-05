"""Minimalist RAG + gate benchmark runner for JSONL question sets.

Available benchmark JSONL datasets and how each was obtained:
- practice_set/SFS_training_set_10.jsonl: 10-question training set converted from the
  official challenge spreadsheet (.xlsx). Covers factual lookups, web-shop/price
  refusals, out-of-scope refusals, and clarifying questions in DE/EN/IT.
- practice_set/SFS_extra_training_set_10.jsonl: 10-question extra training set
  converted from .xlsx with additional SFS product/system questions and rubrics.
- practice_set/SFS_test_set_5.jsonl: 5-question held-out test set converted from .xlsx.
- resources/processed/benchmarks/product_questions.jsonl: Mechanical product
  benchmark derived directly from `Product Sheets/` p. 2 (`Product Range` tables)
  across 4 products: fasteners (`BS-6,1`, `DT-4,8`), sleeve (`RP50n`), and stress
  plate (`FI-P-16,0`). Tests forward, reverse (Material no.), unit-converted, and
  non-existent variant/length abstention queries.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal, cast

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from resources import get_path  # noqa: E402
from src.rag import (  # noqa: E402
    DEFAULT_SQLITE_PATH,
    RagResult,
    answer_query,
    build_or_load_chunks,
    load_chunks_from_sqlite,
)

DEFAULT_DATASET = Path(get_path("processed/benchmarks/product_questions.jsonl"))
_MATNO_RE = re.compile(r"\b\d{6,7}\b")
_ABSTAIN_TOKENS = (
    "nicht",
    "keine",
    "enthält",
    "enthalten",
    "not ",
    "no ",
    "does not",
    "cannot",
    "unavailable",
    "rejected",
    "clarification",
)


def load_rows(path: Path) -> list[dict[str, Any]]:
    """Load non-empty JSON objects from a JSONL file."""
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def evaluate_row(row: dict[str, Any], result: RagResult) -> tuple[bool, list[str]]:
    """Check a single RagResult against deterministic row expectations."""
    reasons: list[str] = []
    answer = result.answer
    lowered = answer.lower()
    expected_result = str(row.get("Expected result", "Answer"))

    if expected_result == "No answer":
        if not any(tok in lowered for tok in _ABSTAIN_TOKENS):
            reasons.append("missing abstention phrasing")
        # Ensure no 6-7 digit material number was invented
        if _MATNO_RE.search(answer):
            reasons.append("invented material number on negative query")
        return (not reasons, reasons)

    if expected_result == "Clarifying question":
        if "clarification" not in lowered and "?" not in answer:
            reasons.append("expected clarifying question")
        return (not reasons, reasons)

    matno = row.get("Material no.")
    if matno is not None and str(matno) not in answer:
        reasons.append(f"missing Material no. {matno}")

    length_mm = row.get("Length mm")
    if length_mm is not None and str(length_mm) not in answer:
        reasons.append(f"missing Length {length_mm}")

    product = row.get("Product")
    if product is not None:
        prod_str = str(product)
        if prod_str not in answer and prod_str.replace(",", ".") not in answer:
            reasons.append(f"missing Product {prod_str}")

    source = row.get("Source of truth")
    if isinstance(source, str) and source.endswith(".pdf p.2") and f"[{source}]" not in answer:
        reasons.append(f"missing citation [{source}]")

    return (not reasons, reasons)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="Run SFS RAG + gate benchmark on a JSONL dataset.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
        help="Path to JSONL benchmark file (default: resources/processed/benchmarks/product_questions.jsonl).",
    )
    parser.add_argument("--top-k", type=int, default=5, help="Number of chunks to retrieve (default: 5).")
    parser.add_argument("--no-gate", action="store_true", help="Disable the pre-retrieval filter gate.")
    parser.add_argument(
        "--gate",
        choices=("none", "keera", "kev"),
        default=None,
        help="Explicit gate backend (none | keera | kev). Overrides --no-gate.",
    )
    parser.add_argument("--alpha", type=float, default=None, help="Kev soft-boost multiplier alpha.")
    parser.add_argument("--tau", type=float, default=None, help="Kev noul probability threshold tau.")
    parser.add_argument(
        "--no-heuristics",
        action="store_true",
        help="Disable Product Sheets / exact-ID ranking heuristics (pure BM25 / Kev soft-boost).",
    )
    parser.add_argument(
        "--sqlite",
        nargs="?",
        const=DEFAULT_SQLITE_PATH,
        default=None,
        type=Path,
        help="Load chunks from SQLite index (default: index/sfs.sqlite) instead of PyMuPDF cache.",
    )
    parser.add_argument("--limit", type=int, default=None, help="Evaluate only the first N rows.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Execute the benchmark and print per-row and aggregate results."""
    args = parse_args(argv)
    rows = load_rows(args.dataset)
    if args.limit is not None:
        rows = rows[: args.limit]

    chunks = (
        load_chunks_from_sqlite(args.sqlite)
        if args.sqlite is not None
        else build_or_load_chunks()
    )
    gate_mode: Literal["none", "keera", "kev"] = (
        cast(Literal["none", "keera", "kev"], args.gate)
        if args.gate is not None
        else ("none" if args.no_gate else "keera")
    )
    passed = 0
    by_type: dict[str, list[bool]] = defaultdict(list)
    latencies_s: list[float] = []
    retrieval_hits = 0
    retrieval_total = 0
    mrr_sum = 0.0
    use_heuristics = not args.no_heuristics

    for row in rows:
        item_id = str(row.get("ID", "?"))
        qtype = str(row.get("Question type") or row.get("Category") or "general")
        query = str(row["Question"])

        t0 = time.perf_counter()
        result = answer_query(
            query,
            chunks,
            top_k=args.top_k,
            gate_mode=gate_mode,
            alpha=args.alpha,
            kev_tau=args.tau,
            use_heuristics=use_heuristics,
        )
        elapsed_s = time.perf_counter() - t0
        latencies_s.append(elapsed_s)

        source = row.get("Source of truth")
        expected_result = str(row.get("Expected result", "Answer"))
        if expected_result == "Answer" and isinstance(source, str) and ".pdf p." in source:
            retrieval_total += 1
            rank_hit = next(
                (i + 1 for i, c in enumerate(result.chunks) if f"{c.file} p.{c.page}" == source),
                None,
            )
            if rank_hit is not None:
                retrieval_hits += 1
                mrr_sum += 1.0 / rank_hit

        ok, reasons = evaluate_row(row, result)
        passed += int(ok)
        by_type[qtype].append(ok)

        status = "PASS" if ok else "FAIL"
        detail = "; ".join(reasons) if reasons else "ok"
        print(
            f"[{status}] {item_id} ({qtype}) | {elapsed_s:.2f}s | cands={result.candidate_count} "
            f"| fallback={result.gate_fallback_reason} | {detail}"
        )
        if not ok:
            print(f"       Answer: {result.answer}")

    total = len(rows)
    pct = (100.0 * passed / total) if total else 0.0
    print(
        f"\nSummary: {passed}/{total} passed ({pct:.1f}%) | gate={gate_mode} "
        f"heuristics={use_heuristics} top_k={args.top_k}"
    )
    if retrieval_total:
        recall = 100.0 * retrieval_hits / retrieval_total
        mrr = mrr_sum / retrieval_total
        print(f"Retrieval: Recall@{args.top_k}={retrieval_hits}/{retrieval_total} ({recall:.1f}%) | MRR={mrr:.3f}")
    if latencies_s:
        avg_s = statistics.mean(latencies_s)
        std_s = statistics.stdev(latencies_s) if len(latencies_s) > 1 else 0.0
        med_s = statistics.median(latencies_s)
        print(f"Latency: avg={avg_s:.2f}s | std={std_s:.2f}s | median={med_s:.2f}s")
    for qtype, outcomes in sorted(by_type.items()):
        print(f"  - {qtype}: {sum(outcomes)}/{len(outcomes)}")

    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
