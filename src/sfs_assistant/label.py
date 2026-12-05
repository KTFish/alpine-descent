"""Photo of a box label or product sheet -> the SFS products on it.

The construction worker "often types the product number from the packaging" (Nick). Here they photograph it.

OCR model: PP-OCR (PaddleOCR detection + recognition, open weights, Apache-2.0) run through RapidOCR on ONNX
Runtime, CPU only, about a second per photo. No vision LLM on purpose: an LLM can "read" a plausible product code
that is not on the label; an OCR model only returns characters it sees.

Nothing is guessed afterwards either. A product counts as recognised only if
  * a 6-7 digit number on the label is an SFS article number in our fact tables (exact product and length,
    with the document page that lists it), or
  * a code on the label is a known SFS product code or family (the pipeline's own vocabulary).
The user then picks the product and asks; this module never asks the pipeline anything itself.
"""

from __future__ import annotations

import contextlib
import re
import time
from functools import lru_cache
from typing import Any

from .core import codes

MAX_SIDE = 1600  # longer photos are scaled down; labels stay readable and OCR stays ~1 s on a CPU
MIN_SCORE = 0.5


@lru_cache(maxsize=1)
def _ocr() -> Any:
    from rapidocr_onnxruntime import RapidOCR  # PP-OCR models ship inside the package (ONNX)

    return RapidOCR()


def warm() -> None:
    """Load the OCR models once (a few hundred ms), so the first photo is not slow."""
    with contextlib.suppress(Exception):  # OCR is optional; the chat works without it
        _ocr()


def _decode(data: bytes) -> Any:
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not an image")
    h, w = img.shape[:2]
    k = MAX_SIDE / max(h, w)
    if k < 1:
        img = cv2.resize(img, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
    return img


# OCR confusions inside codes: "BS-6.1 x 100" / "BS-6,1X100" are handled by codes.key(); these are the letter/digit
# mix-ups PP-OCR makes on small print, applied only next to digits
_FIX = [(re.compile(r"(?<=\d)[oO](?=\d)|(?<=[-,.])[oO](?=\d)"), "0"), (re.compile(r"(?<=\d)[lI](?=\d)"), "1")]


def _clean(line: str) -> str:
    for rx, rep in _FIX:
        line = rx.sub(rep, line)
    return codes.clean(line)


def _products(lines: list[str]) -> list[dict[str, Any]]:
    from .retrieval import facts

    found: dict[str, dict[str, Any]] = {}
    text = "\n".join(lines)
    # 1. article numbers: exact product + length, with the page that lists them
    for no in dict.fromkeys(codes.MAT_NO.findall(text)):
        for r in facts.by_material_no(no):
            code = r.get("product_code") or r.get("code")
            if not code:
                continue
            k = codes.key(code)
            if k in found:
                continue
            src = facts.source_for(r["doc_id"], r.get("page"), r.get("page_pdf")) if r.get("doc_id") else None
            found[k] = {
                "code": code,
                "family": r.get("family_code"),
                "via": "art_no",
                "art_no": no,
                "source": src.label if src else None,
            }
    # 2. product codes and families from the vocabulary
    ci = facts.code_index()
    for line in lines:
        for res in ci.resolve(line):
            if not (res.exists or res.family_known):
                continue
            k = res.key if res.exists else (res.family or res.key)
            if any(k == f or codes.split(f)[0] == k for f in found):
                continue  # already known from its article number
            display = ci.codes.get(res.key) if res.exists else ci.families.get(res.family or "", res.surface)
            found[k] = {
                "code": display or res.surface,
                "family": ci.families.get(res.family or ""),
                "via": "code",
                "art_no": None,
                "source": None,
                "exists": res.exists,
            }
    return list(found.values())


def read(data: bytes) -> dict[str, Any]:
    t0 = time.perf_counter()
    img = _decode(data)
    result, _elapse = _ocr()(img)
    lines = [_clean(t) for _box, t, score in (result or []) if float(score) >= MIN_SCORE and t.strip()]
    t_ocr = time.perf_counter()
    products = _products(lines)
    return {
        "lines": lines,
        "products": products,
        "ocr_ms": round((t_ocr - t0) * 1000),
        "match_ms": round((time.perf_counter() - t_ocr) * 1000),
        "model": "PP-OCR (RapidOCR, ONNX, CPU)",
    }
