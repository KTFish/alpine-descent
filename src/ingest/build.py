"""Command-line entry point for local SFS ingest."""

from __future__ import annotations

import argparse
from pathlib import Path

from resources import get_path
from src.doc_mapper import CORPUS_ROOT_ELEMENT
from src.ingest.checks import check_phase7
from src.ingest.latest import build_latest
from src.ingest.manifest import build_manifest
from src.ingest.metadata import PlanMismatch
from src.ingest.phase3 import build_phase3
from src.ingest.phase4 import build_phase4
from src.ingest.products import build_products


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("1", "3", "4", "5", "6", "7", "all"), required=True)
    parser.add_argument(
        "--approve-manual-skips",
        action="store_true",
        help="Apply operating-instruction language skips after review of the isoweld-B sample.",
    )
    args = parser.parse_args()
    root = Path(get_path(CORPUS_ROOT_ELEMENT))
    output = Path(get_path("")).parent / "index"
    if args.phase in {"1", "all"}:
        try:
            clean = build_manifest(root, output, approve_manual_skips=args.approve_manual_skips)
        except PlanMismatch as exc:
            parser.exit(1, f"Manifest needs review: {exc}\nSee index/reports/phase1.md.\n")
        print("See index/reports/phase1.md for the manifest results.")
        if not clean:
            return 1
    if args.phase in {"3", "all"}:
        try:
            clean = build_phase3(root, output)
        except PlanMismatch as exc:
            parser.exit(1, f"Phase 3 needs review: {exc}\nSee index/reports/phase3.md.\n")
        print("See index/reports/phase3.md for the non-PDF reader results.")
        if not clean:
            return 1
    if args.phase in {"4", "all"}:
        try:
            clean = build_phase4(root, output)
        except PlanMismatch as exc:
            parser.exit(1, f"Phase 4 needs review: {exc}\nSee index/reports/phase4.md.\n")
        print("See index/reports/phase4.md for the PDF pieces and table review.")
        if not clean:
            return 1
    if args.phase in {"5", "all"}:
        try:
            clean = build_products(root, output)
        except PlanMismatch as exc:
            parser.exit(1, f"Phase 5 needs review: {exc}\n")
        print("See index/reports/phase5.md for the product codes and change review.")
        if not clean:
            return 1
    if args.phase in {"6", "all"}:
        try:
            clean = build_latest(output)
        except PlanMismatch as exc:
            parser.exit(1, f"Phase 6 needs review: {exc}\n")
        print("See index/reports/phase6.md for supersession and the hand-check list.")
        if not clean:
            return 1
    if args.phase in {"7", "all"}:
        try:
            clean = check_phase7(output, output.parent)
        except PlanMismatch as exc:
            parser.exit(1, f"Phase 7 needs review: {exc}\n")
        print("See index/reports/phase7.md for the SQLite evidence checks.")
        if not clean:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
