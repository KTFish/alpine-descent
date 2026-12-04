"""Baseline evaluation script for the SFS pre-retrieval filter gate."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.gate import classify_query, create_client  # noqa: E402

DEFAULT_DATASET = REPO_ROOT / "practice_set" / "SFS_training_set_10.jsonl"
# FS-032 asks about BS-6,1 on concrete; the gate must pass it through so RAG can
# refuse the unsupported substrate and list documented concrete fasteners.
PASS_THROUGH_NO_ANSWER_IDS = {"FS-032"}


def load_rows(path: Path) -> list[dict[str, str]]:
    """Load JSONL evaluation rows."""
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    rows = load_rows(DEFAULT_DATASET)
    client = create_client()

    must_handle_total = 0
    false_rejections = 0
    early_reject_candidates = 0
    early_rejections = 0
    fallbacks = 0

    print(f"Evaluating {len(rows)} items from {DEFAULT_DATASET.relative_to(REPO_ROOT)}...\n")
    print(f"{'ID':<8} {'Expected':<20} {'Decision':<10} {'Category':<18} {'Latency':>9} {'Fallback'}")
    print("-" * 78)

    for row in rows:
        item_id = row["ID"]
        expected_result = row["Expected result"]
        result = classify_query(row["Question"], client=client, query_id=item_id)

        if result.fallback_triggered:
            fallbacks += 1

        must_handle = expected_result in {"Answer", "Clarifying question"} or item_id in PASS_THROUGH_NO_ANSWER_IDS
        if must_handle:
            must_handle_total += 1
            if result.decision != "handle":
                false_rejections += 1
        else:
            early_reject_candidates += 1
            if result.decision == "reject":
                early_rejections += 1

        print(
            f"{item_id:<8} {expected_result:<20} {result.decision:<10} "
            f"{result.reason_category:<18} {result.latency_ms:>7.1f}ms {result.fallback_triggered}"
        )

    false_rejection_rate = (false_rejections / must_handle_total * 100.0) if must_handle_total else 0.0
    early_rejection_rate = (
        (early_rejections / early_reject_candidates * 100.0) if early_reject_candidates else 0.0
    )

    print("\nSummary:")
    print(f"  Must-handle items (Answer + Clarifying + FS-032): {must_handle_total}")
    print(f"  False rejections: {false_rejections}/{must_handle_total} ({false_rejection_rate:.1f}%)")
    print(f"  Early-reject candidates: {early_reject_candidates}")
    print(f"  Early rejections: {early_rejections}/{early_reject_candidates} ({early_rejection_rate:.1f}%)")
    print(f"  Fallbacks triggered: {fallbacks}/{len(rows)}")

    return 0 if false_rejections == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
