"""Digest of the human review feedback (review mode, /review): counts per set and the non-correct rows.

usage: uv run python scripts/review_digest.py [--set holdout_v1] [--all-stamps] [--since 2026-12-05T08:00]
Reads ../data/derived/review/feedback.jsonl (outside the repo). Latest verdict per (set, id) wins.
By default only verdicts given at the newest code stamp of each set are counted, so the score is a first pass on one
code version; --all-stamps counts every latest verdict.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

FEEDBACK = Path(__file__).resolve().parents[2] / "data" / "derived" / "review" / "feedback.jsonl"
POINTS = {"correct": 1, "partial": 0.5, "wrong": -3, "should_refuse": -3, "should_ask": -0.5,
          "needless_refusal": -0.5, "needless_clarify": -0.5}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set")
    ap.add_argument("--all-stamps", action="store_true")
    ap.add_argument("--since", default="")
    a = ap.parse_args()
    latest: dict[tuple[str, str], dict] = {}
    for line in FEEDBACK.read_text(encoding="utf-8").splitlines() if FEEDBACK.is_file() else []:
        r = json.loads(line)
        if (a.set and r["set"] != a.set) or r.get("at", "") < a.since:
            continue
        latest[(r["set"], r["id"])] = r
    by_set: dict[str, list[dict]] = defaultdict(list)
    for r in latest.values():
        by_set[r["set"]].append(r)
    for s, rows in sorted(by_set.items()):
        if not a.all_stamps:
            newest = max(rows, key=lambda r: r.get("at", ""))["stamp"]
            rows = [r for r in rows if r["stamp"] == newest]
        judged = [r for r in rows if r["verdict"] != "unsure"]
        c = Counter(r["verdict"] for r in judged)
        score = sum(POINTS.get(r["verdict"], 0) for r in judged)
        ok = c["correct"] + c["partial"]
        print(f"== {s}  stamp {rows[0]['stamp'] if rows else '-'}  judged {len(judged)}  score {score:+.1f}  "
              f"accuracy {100 * ok / max(len(judged), 1):.0f}%  FP {c['wrong'] + c['should_refuse']}  "
              f"source wrong {sum(r.get('source_wrong', False) for r in judged)}  "
              f"gateway {sum(r.get('gateway_issue', False) for r in judged)}")
        print("   " + ", ".join(f"{k} {v}" for k, v in c.most_common()))
        for r in sorted(judged, key=lambda r: (POINTS.get(r["verdict"], 0), r["id"])):
            if r["verdict"] == "correct" and not r.get("source_wrong") and not r.get("note"):
                continue
            flags = "".join([" [source wrong]" if r.get("source_wrong") else "", " [gateway]" if r.get("gateway_issue") else ""])
            print(f"\n-- {r['id']} {r['verdict']}{flags} ({r.get('route')}, {r.get('confidence')})")
            print(f"   Q: {r['q']}")
            print(f"   A: {(r.get('answer') or '').replace(chr(10), ' / ')[:400]}")
            if r.get("note"):
                print(f"   NOTE: {r['note']}")
            if r.get("ideal"):
                print(f"   IDEAL: {r['ideal']}")


if __name__ == "__main__":
    main()
