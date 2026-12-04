"""Baseline evaluation script for the V2 two-stage SFS pre-retrieval filter gate."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.gate import classify_query, create_client  # noqa: E402

GATE_VERSION = "v2"
DEFAULT_DATASET = REPO_ROOT / "practice_set" / "SFS_training_set_10.jsonl"
DEFAULT_CACHE = REPO_ROOT / ".cache" / "eval_gate_cache.json"

ID_EXPECTED_OVERRIDES: dict[str, str] = {
    "FS-032": "handle",
    "FS-036": "clarify",
}


def load_rows(path: Path) -> list[dict[str, str]]:
    """Load JSONL evaluation rows."""
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def load_cache(path: Path) -> dict[str, dict[str, Any]]:
    """Load cached model classifications from JSON."""
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) else {}


def save_cache(path: Path, cache: dict[str, dict[str, Any]]) -> None:
    """Persist model classifications to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(cache, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def map_expected(row: dict[str, str]) -> str:
    """Map dataset row to 3-way expected gate decision (handle | reject | clarify)."""
    item_id = row.get("ID", "")
    if item_id in ID_EXPECTED_OVERRIDES:
        return ID_EXPECTED_OVERRIDES[item_id]
    expected_result = row.get("Expected result", "")
    if expected_result == "Answer":
        return "handle"
    if expected_result == "Clarifying question":
        return "clarify"
    return "reject"


def map_decision(decision: str) -> str:
    """Normalize gate decision into the 3-way evaluation label."""
    if decision in {"handle", "reject", "clarify"}:
        return decision
    return "reject"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate the SFS V2 pre-retrieval filter gate.")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Ignore cached results and re-query the model for all items.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    rows = load_rows(DEFAULT_DATASET)
    cache = {} if args.refresh else load_cache(DEFAULT_CACHE)
    client = None
    cache_dirty = False

    must_handle_total = 0
    false_rejections = 0
    early_exit_candidates = 0
    early_exits = 0
    correct = 0
    fallbacks = 0
    latencies: list[float] = []

    print(f"Evaluating {len(rows)} items from {DEFAULT_DATASET.relative_to(REPO_ROOT)} (gate={GATE_VERSION})...\n")
    print(
        f"{'ID':<8} {'Expected':<9} {'Predicted':<9} {'Category':<18} "
        f"{'Latency':>9} {'Files':>6} {'Cached':<6} {'Mapped Paths'}"
    )
    print("-" * 110)

    for row in rows:
        item_id = row["ID"]
        question = row["Question"]
        source_of_truth = row.get("Source of truth", "")
        expected_label = map_expected(row)

        cached_entry = cache.get(item_id)
        cache_hit = (
            not args.refresh
            and cached_entry is not None
            and cached_entry.get("gate_version") == GATE_VERSION
            and cached_entry.get("question") == question
        )
        if cache_hit and cached_entry is not None:
            decision = str(cached_entry["decision"])
            reason_category = str(cached_entry["reason_category"])
            latency_ms = float(cached_entry["latency_ms"])
            fallback_triggered = bool(cached_entry["fallback_triggered"])
            mapped_paths = list(cached_entry.get("mapped_paths", []))
            resolved_files_count = int(cached_entry.get("resolved_files_count", 0))
            is_cached = True
        else:
            if client is None:
                client = create_client()
            result = classify_query(question, client=client, query_id=item_id)
            decision = result.decision
            reason_category = result.reason_category
            latency_ms = result.latency_ms
            fallback_triggered = result.fallback_triggered
            mapped_paths = result.mapped_paths
            resolved_files_count = len(result.resolved_files)
            cache[item_id] = {
                "gate_version": GATE_VERSION,
                "question": question,
                "decision": decision,
                "reason_category": reason_category,
                "latency_ms": latency_ms,
                "fallback_triggered": fallback_triggered,
                "mapped_paths": mapped_paths,
                "resolved_files_count": resolved_files_count,
                "failed_questions": result.failed_questions,
            }
            cache_dirty = True
            is_cached = False

        predicted_label = map_decision(decision)
        latencies.append(latency_ms)

        if fallback_triggered:
            fallbacks += 1
        if predicted_label == expected_label:
            correct += 1

        if expected_label == "handle":
            must_handle_total += 1
            if predicted_label != "handle":
                false_rejections += 1
        else:
            early_exit_candidates += 1
            if predicted_label == expected_label:
                early_exits += 1

        paths_str = ", ".join(mapped_paths) if mapped_paths else "[]"
        print(
            f"{item_id:<8} {expected_label:<9} {predicted_label:<9} {reason_category:<18} "
            f"{latency_ms:>7.1f}ms {resolved_files_count:>6} {str(is_cached):<6} {paths_str}"
        )
        print(f"         Source of truth: {source_of_truth}")

    if cache_dirty or args.refresh:
        save_cache(DEFAULT_CACHE, cache)

    accuracy = (correct / len(rows) * 100.0) if rows else 0.0
    false_rejection_rate = (false_rejections / must_handle_total * 100.0) if must_handle_total else 0.0
    early_exit_rate = (early_exits / early_exit_candidates * 100.0) if early_exit_candidates else 0.0
    avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0
    max_latency = max(latencies) if latencies else 0.0

    print("\nSummary:")
    print(f"  3-way Accuracy: {correct}/{len(rows)} ({accuracy:.1f}%)")
    print(f"  Must-handle items (FS-003, FS-004, FS-006, FS-009, FS-032): {must_handle_total}")
    print(f"  False rejections: {false_rejections}/{must_handle_total} ({false_rejection_rate:.1f}%)")
    print(f"  Early-exit candidates (reject + clarify): {early_exit_candidates}")
    print(f"  Exact early exits: {early_exits}/{early_exit_candidates} ({early_exit_rate:.1f}%)")
    print(f"  Fallbacks triggered: {fallbacks}/{len(rows)}")
    print(f"  Latency avg / max: {avg_latency:.1f}ms / {max_latency:.1f}ms")
    print(f"  Cache file: {DEFAULT_CACHE.relative_to(REPO_ROOT)}")

    return 0 if false_rejections == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
