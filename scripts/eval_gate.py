"""Baseline evaluation script for the SFS pre-retrieval filter gate."""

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

DEFAULT_DATASET = REPO_ROOT / "practice_set" / "SFS_training_set_10.jsonl"
DEFAULT_CACHE = REPO_ROOT / ".cache" / "eval_gate_cache.json"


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


def map_expected(expected_result: str) -> str:
    """Map dataset expected result to binary Answer / No answer."""
    return "Answer" if expected_result in {"Answer", "Clarifying question"} else "No answer"


def map_decision(decision: str) -> str:
    """Map gate decision to binary Answer / No answer."""
    return "Answer" if decision == "handle" else "No answer"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate the SFS pre-retrieval filter gate.")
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
    early_reject_candidates = 0
    early_rejections = 0
    correct = 0
    fallbacks = 0

    print(f"Evaluating {len(rows)} items from {DEFAULT_DATASET.relative_to(REPO_ROOT)}...\n")
    print(f"{'ID':<8} {'Expected':<12} {'Predicted':<12} {'Decision':<10} {'Category':<18} {'Latency':>9} {'Cached'}")
    print("-" * 86)

    for row in rows:
        item_id = row["ID"]
        question = row["Question"]
        expected_label = map_expected(row["Expected result"])

        cached_entry = cache.get(item_id)
        if not args.refresh and cached_entry is not None and cached_entry.get("question") == question:
            decision = cached_entry["decision"]
            reason_category = cached_entry["reason_category"]
            latency_ms = float(cached_entry["latency_ms"])
            fallback_triggered = bool(cached_entry["fallback_triggered"])
            is_cached = True
        else:
            if client is None:
                client = create_client()
            result = classify_query(question, client=client, query_id=item_id)
            decision = result.decision
            reason_category = result.reason_category
            latency_ms = result.latency_ms
            fallback_triggered = result.fallback_triggered
            cache[item_id] = {
                "question": question,
                "decision": decision,
                "reason_category": reason_category,
                "latency_ms": latency_ms,
                "fallback_triggered": fallback_triggered,
            }
            cache_dirty = True
            is_cached = False

        predicted_label = map_decision(decision)

        if fallback_triggered:
            fallbacks += 1
        if predicted_label == expected_label:
            correct += 1

        if expected_label == "Answer":
            must_handle_total += 1
            if predicted_label != "Answer":
                false_rejections += 1
        else:
            early_reject_candidates += 1
            if predicted_label == "No answer":
                early_rejections += 1

        print(
            f"{item_id:<8} {expected_label:<12} {predicted_label:<12} {decision:<10} "
            f"{reason_category:<18} {latency_ms:>7.1f}ms {is_cached}"
        )

    if cache_dirty or args.refresh:
        save_cache(DEFAULT_CACHE, cache)

    accuracy = (correct / len(rows) * 100.0) if rows else 0.0
    false_rejection_rate = (false_rejections / must_handle_total * 100.0) if must_handle_total else 0.0
    early_rejection_rate = (early_rejections / early_reject_candidates * 100.0) if early_reject_candidates else 0.0

    print("\nSummary:")
    print(f"  Accuracy: {correct}/{len(rows)} ({accuracy:.1f}%)")
    print(f"  Must-handle items (Answer + Clarifying): {must_handle_total}")
    print(f"  False rejections: {false_rejections}/{must_handle_total} ({false_rejection_rate:.1f}%)")
    print(f"  Early-reject candidates: {early_reject_candidates}")
    print(f"  Early rejections: {early_rejections}/{early_reject_candidates} ({early_rejection_rate:.1f}%)")
    print(f"  Fallbacks triggered: {fallbacks}/{len(rows)}")
    print(f"  Cache file: {DEFAULT_CACHE.relative_to(REPO_ROOT)}")

    return 0 if false_rejections == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
