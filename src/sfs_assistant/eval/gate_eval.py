"""Filter-gate eval: does the gate reject exactly the out-of-scope questions?

A gate is `Callable[[str], tuple[str, float]]` returning (decision in {'handle', 'reject'}, p). Gold: items with
expected_result 'No answer' (except traps, which the SQL premise check handles) should be rejected; 'Answer' and 'Clarifying question' items should be handled.
Note that some 'No answer' items deserve an informative reply (e.g. alternatives), so a gate that handles them is
not necessarily wrong end-to-end; this eval measures the gate in isolation.

    uv run python -m src.sfs_assistant.eval.gate_eval --gate package.module:function [--sets train,extra]
"""

from __future__ import annotations

import argparse
import importlib
import sys
import time
from collections.abc import Callable
from typing import Any

from .datasets import EvalItem, load_sets

GateFn = Callable[[str], tuple[str, float]]


def evaluate_gate(gate: GateFn, items: list[EvalItem]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for it in items:
        t0 = time.perf_counter()
        err = None
        try:
            decision, p = gate(it.question)
        except Exception as exc:
            decision, p, err = "handle", float("nan"), f"{type(exc).__name__}: {exc}"
        ms = (time.perf_counter() - t0) * 1000
        # traps (nonexistent lengths/codes, product/substrate mismatches) are in scope: the SQL premise check
        # handles them, not the scope gate
        gold = "reject" if it.expected_result == "No answer" and "trap" not in (it.category or "").lower() else "handle"
        rows.append({"id": it.id, "lang": it.lang, "gold": gold, "decision": decision, "p": p, "ms": ms, "error": err})
    tp = sum(r["gold"] == "reject" and r["decision"] == "reject" for r in rows)
    fp = sum(r["gold"] == "handle" and r["decision"] == "reject" for r in rows)
    fn = sum(r["gold"] == "reject" and r["decision"] != "reject" for r in rows)
    tn = sum(r["gold"] == "handle" and r["decision"] != "reject" for r in rows)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1: float | None = None
    if precision is not None and recall is not None:
        f1 = 2 * precision * recall / (precision + recall) if precision + recall > 0 else 0.0
    n = len(rows)
    return {
        "n": n,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "reject_precision": precision,
        "reject_recall": recall,
        "reject_f1": f1,
        "abstention_rate": (tp + fp) / n if n else None,
        "mean_ms": sum(r["ms"] for r in rows) / n if n else None,
        "errors": sum(1 for r in rows if r["error"]),
        "rows": rows,
    }


def _load_gate(spec: str) -> GateFn:
    mod, _, fn = spec.partition(":")
    obj = getattr(importlib.import_module(mod), fn or "gate")
    return obj  # type: ignore[no-any-return]


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Evaluate a handle/reject gate on the eval sets.")
    ap.add_argument("--gate", required=True, help="module:function returning (decision, p)")
    ap.add_argument("--sets", default="train,extra")
    ap.add_argument("--include-test", action="store_true")
    args = ap.parse_args(argv)
    items = load_sets(args.sets.split(","), include_test=args.include_test)
    res = evaluate_gate(_load_gate(args.gate), items)
    for r in res["rows"]:
        mark = "" if (r["gold"] == r["decision"]) else "  <-- wrong"
        print(
            f"{r['id']:<8} {r['lang']:<3} gold={r['gold']:<7} got={r['decision']:<7} p={r['p']:.2f} "
            f"{r['ms']:7.1f}ms{mark}{'  ERR ' + r['error'] if r['error'] else ''}"
        )
    summary = {k: v for k, v in res.items() if k != "rows"}
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
