"""Ingest tests need the ingest extra (docling, pdfplumber, ...); skipped where it is not installed."""

import importlib.util

collect_ignore_glob = [] if importlib.util.find_spec("docling") else ["test_*.py"]
