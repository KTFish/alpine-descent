"""CLI runner for the SFS BM25 PDF retrieval and cited RAG baseline."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import cast

import structlog

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.rag import answer_query, build_or_load_chunks  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the RAG runner."""
    parser = argparse.ArgumentParser(description="Run SFS BM25 PDF retrieval + cited RAG.")
    parser.add_argument("--query", required=True, help="Technical question to answer.")
    parser.add_argument("--top-k", type=int, default=5, help="Number of chunks to retrieve (default: 5).")
    parser.add_argument("--use-gate", action="store_true", help="Enable two-stage pre-retrieval filter gate.")
    parser.add_argument("--rebuild-cache", action="store_true", help="Rebuild the PDF chunk cache.")
    return parser.parse_args(argv)


def _configure_structlog() -> structlog.typing.FilteringBoundLogger:
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(colors=True),
        ],
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=True,
    )
    return cast(structlog.typing.FilteringBoundLogger, structlog.get_logger("run_rag"))


def main(argv: list[str] | None = None) -> int:
    """Load/build chunk cache, run RAG query, log metadata via structlog, and print answer."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    log = _configure_structlog()
    args = parse_args(argv)

    chunks = build_or_load_chunks(rebuild=args.rebuild_cache)
    result = answer_query(
        args.query,
        chunks,
        top_k=args.top_k,
        use_gate=args.use_gate,
    )

    log.info(
        "rag_result",
        sources=[f"{chunk.file} p.{chunk.page}" for chunk in result.chunks],
        candidates_count=result.candidate_count,
        gate_enabled=result.gate_used,
        gate_fallback_reason=result.gate_fallback_reason,
    )
    print(result.answer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
