"""Minimal GPU reranker service (open weights: BAAI/bge-reranker-v2-m3) for a helper machine.

    pip install torch sentence-transformers fastapi uvicorn
    python rerank_server.py            # listens on 127.0.0.1:8100
    POST /rerank {"query": "...", "passages": ["...", ...]} -> {"scores": [...], "ms": ...}

Reach it through an SSH tunnel (ssh -L 8100:localhost:8100 user@host) and set
SFS_RERANK_URL=http://127.0.0.1:8100/rerank on the pipeline side. Stateless: passages are scored and
discarded, nothing is written to disk.
"""

from __future__ import annotations

import os
import time

import torch
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel
from sentence_transformers import CrossEncoder

MODEL = os.getenv("RERANK_MODEL", "BAAI/bge-reranker-v2-m3")
model = CrossEncoder(
    MODEL,
    device="cuda" if torch.cuda.is_available() else "cpu",
    max_length=512,
    model_kwargs={"torch_dtype": torch.float16} if torch.cuda.is_available() else {},
)
app = FastAPI()


class Req(BaseModel):
    query: str
    passages: list[str]


@app.post("/rerank")
def rerank(req: Req) -> dict[str, object]:
    t0 = time.perf_counter()
    scores = model.predict([(req.query, p) for p in req.passages], batch_size=32) if req.passages else []
    return {"scores": [float(s) for s in scores], "ms": round((time.perf_counter() - t0) * 1000, 1), "model": MODEL}


@app.get("/health")
def health() -> dict[str, object]:
    return {"ok": True, "model": MODEL, "cuda": torch.cuda.is_available()}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8100")))
