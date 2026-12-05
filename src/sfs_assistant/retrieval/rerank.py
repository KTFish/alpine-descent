"""Cross-encoder reranking with bge-reranker-v2-m3 (open weights).

Runs in-process (SFS_RERANK_DEVICE=cpu|cuda) or calls a small HTTP service (SFS_RERANK_URL) hosted on a GPU box
(4070 laptop / Precision). If neither works, the caller keeps the fused order.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

MODEL = os.getenv("SFS_RERANK_MODEL", "BAAI/bge-reranker-v2-m3")
URL = os.getenv("SFS_RERANK_URL", "")
MAX_CHARS = 1800


@lru_cache(maxsize=1)
def _model() -> Any:
    from sentence_transformers import CrossEncoder

    return CrossEncoder(MODEL, device=os.getenv("SFS_RERANK_DEVICE", "cpu"), max_length=512)


def _texts(uids: list[int]) -> dict[int, str]:
    from .facts import _q

    rows = _q(f"SELECT page_uid, header, text FROM pages WHERE page_uid IN ({','.join('?' * len(uids))})", tuple(uids))
    return {r["page_uid"]: f"{r['header']}\n{r['text'][:MAX_CHARS]}" for r in rows}


def scores(query: str, passages: list[str]) -> list[float]:
    if URL:
        import httpx

        r = httpx.post(URL, json={"query": query, "passages": passages}, timeout=6.0)
        r.raise_for_status()
        return [float(x) for x in r.json()["scores"]]
    return [float(x) for x in _model().predict([(query, p) for p in passages])]


def rerank(query: str, pool: list[tuple[float, int]], k: int) -> list[tuple[float, int]]:
    uids = [u for _, u in pool]
    txt = _texts(uids)
    cand = [u for u in uids if u in txt]
    sc = scores(query, [txt[u] for u in cand])
    ranked = sorted(zip(sc, cand, strict=True), reverse=True)
    return ranked[:k]
