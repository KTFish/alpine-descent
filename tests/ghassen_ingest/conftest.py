"""Ghassen's ingest tests need his extra dependencies (docling, pdfplumber, ...); skipped where they are not installed."""

import importlib.util

collect_ignore_glob = [] if importlib.util.find_spec("docling") else ["test_*.py"]
