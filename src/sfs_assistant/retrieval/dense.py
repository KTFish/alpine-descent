"""Dense retrieval with bge-m3 (open weights, multilingual: DE/FR/IT questions vs EN-only product sheets).

Build:  uv run python -m src.sfs_assistant.retrieval.dense build      (writes SFS_DERIVED_DIR/vectors/)
Query:  search(text, k) -> list[page_uid]

Vectors are SFS-derived and live outside the repo. Optional: if the vectors or the model are missing,
search() raises and the caller falls back to BM25 + entity retrieval.
"""

from __future__ import annotations

import json
import os
import sys
import time
from functools import lru_cache
from typing import Any

import numpy as np

from ..config import SETTINGS

MODEL = os.getenv("SFS_EMBED_MODEL", "BAAI/bge-m3")
MAX_CHARS = 3000


@lru_cache(maxsize=1)
def _model() -> Any:
    from sentence_transformers import SentenceTransformer

    device = os.getenv("SFS_EMBED_DEVICE", "cpu")
    m = SentenceTransformer(MODEL, device=device)
    m.max_seq_length = 1024
    return m


@lru_cache(maxsize=1)
def _index() -> tuple[np.ndarray, np.ndarray]:
    d = SETTINGS.vectors_dir
    vecs = np.load(d / "pages.npy")
    uids = np.load(d / "pages_uid.npy")
    return vecs, uids


def embed(texts: list[str], batch_size: int = 16) -> np.ndarray:
    v = _model().encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
    return np.asarray(v, dtype=np.float32)


def search(text: str, k: int = 40) -> list[int]:
    vecs, uids = _index()
    q = embed([text])[0]
    scores = vecs @ q
    top = np.argsort(-scores)[:k]
    return [int(uids[i]) for i in top]


def build() -> None:
    from .facts import _q

    rows = _q(
        "SELECT p.page_uid, p.header, p.text FROM pages p JOIN docs d ON d.doc_id=p.doc_id "
        "WHERE d.role != 'excluded' ORDER BY p.page_uid"
    )
    texts = [f"{r['header']}\n{r['text'][:MAX_CHARS]}" for r in rows]
    uids = np.array([r["page_uid"] for r in rows], dtype=np.int64)
    print(f"embedding {len(texts)} pages with {MODEL} ...", flush=True)
    t0 = time.perf_counter()
    vecs = embed(texts)
    dt = time.perf_counter() - t0
    out = SETTINGS.vectors_dir
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "pages.npy", vecs)
    np.save(out / "pages_uid.npy", uids)
    (out / "meta.json").write_text(json.dumps({"model": MODEL, "n": len(texts), "seconds": round(dt, 1)}), encoding="utf-8")
    print(f"done: {vecs.shape} in {dt:.0f}s -> {out}")


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "build":
    build()
