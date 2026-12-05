"""Stand-in for Jan's repo-root `resources.py`: maps his resource names onto our data layout.

His code asks for `raw/SFS_HackApertus_Basel_2026` (the corpus) and `processed/...` (his BM25 chunk cache). The corpus
is SETTINGS.data_dir; the cache goes to SETTINGS.derived_dir/jan/ (outside the repo, like all our derived data).
"""

from __future__ import annotations

from ...config import SETTINGS

_CORPUS = "raw/SFS_HackApertus_Basel_2026"


def get_path(element: str) -> str:
    if element == _CORPUS or element.startswith(_CORPUS + "/"):
        return str(SETTINGS.data_dir / element[len(_CORPUS) :].lstrip("/"))
    rest = element.split("/", 1)[1] if element.startswith("processed/") else element
    return str(SETTINGS.derived_dir / "jan" / rest)
