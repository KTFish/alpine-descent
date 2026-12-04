"""Deterministic document ids shared by all ingest stages (pages, fact tables, supersession)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath

from ..config import SETTINGS


def rel_path(path: str | Path) -> str:
    """Path relative to SFS_DATA_DIR in POSIX form (stable across machines)."""
    p = Path(path)
    try:
        p = p.resolve().relative_to(SETTINGS.data_dir.resolve())
    except ValueError:
        pass
    return str(PurePosixPath(*p.parts))


def doc_id_for(path: str | Path) -> str:
    """Slug of the relative path (lowercase, non-alnum -> '-', max 80 chars) + '-' + sha1(rel)[:6]."""
    rel = rel_path(path)
    slug = re.sub(r"[^a-z0-9]+", "-", rel.lower()).strip("-")[:80].rstrip("-")
    return f"{slug}-{hashlib.sha1(rel.encode('utf-8')).hexdigest()[:6]}"
