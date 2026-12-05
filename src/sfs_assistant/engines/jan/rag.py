"""Minimal BM25 PDF retrieval and cited RAG baseline over SFS product documents."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import fitz
from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel
from rank_bm25 import BM25Okapi

from .doc_mapper import CORPUS_ROOT_ELEMENT, CORPUS_ROOT_REL
from .gate import classify_query, create_client, get_llm_model
from .paths import get_path

logger = logging.getLogger(__name__)

DEFAULT_INCLUDE_DIRS: tuple[str, ...] = ("Catalogues", "Product Sheets")
DEFAULT_CHUNK_SIZE = 1200
DEFAULT_OVERLAP = 200
DEFAULT_CACHE_ELEMENT = "processed/bm25_chunks.jsonl"
DEFAULT_GENERATION_TIMEOUT = 30.0

_TOKEN_RE = re.compile(r"[^\W_]+(?:[-.,][^\W_]+)*", re.UNICODE)
_SUBTOKEN_SPLIT_RE = re.compile(r"[-.,]+")

RAG_SYSTEM_PROMPT = (
    "You are the SFS flat-roof fastening technical assistant. "
    "Answer the user's question in complete sentences (never key-value labels or bullet fragments) "
    "using ONLY the provided document excerpts. "
    "Cite every factual claim inline by copying the exact bracketed header from the supporting excerpt "
    "(for example, [Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf p.2]). "
    "If the excerpts do not contain enough information to answer the question, "
    "state that clearly in complete sentences without inventing specifications or values. "
    "CRITICAL: Always write your entire response in the exact same language as the Question "
    "(e.g., respond in German if the Question is in German, even when the excerpts are in English "
    "or when information is missing)."
)


class Chunk(BaseModel):
    """A single overlapping text window extracted from a PDF page."""

    file: str
    page: int
    text: str


class RagResult(BaseModel):
    """Structured output of a retrieval-augmented generation query."""

    query: str
    answer: str
    chunks: list[Chunk]
    gate_used: bool
    candidate_count: int
    gate_fallback_reason: str | None = None


def tokenize(text: str) -> list[str]:
    """Tokenize text preserving compound codes and Unicode letters alongside subtokens."""
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(text.lower()):
        token = match.group(0)
        tokens.append(token)
        if any(sep in token for sep in ("-", ".", ",")):
            for sub in _SUBTOKEN_SPLIT_RE.split(token):
                if sub:
                    tokens.append(sub)
    return tokens


def _expected_meta(
    include_dirs: tuple[str, ...],
    chunk_size: int,
    overlap: int,
) -> dict[str, object]:
    return {
        "include_dirs": list(include_dirs),
        "chunk_size": chunk_size,
        "overlap": overlap,
    }


def _try_load_cached_chunks(
    cache_path: Path,
    include_dirs: tuple[str, ...],
    chunk_size: int,
    overlap: int,
) -> list[Chunk] | None:
    if not cache_path.exists():
        return None
    try:
        with cache_path.open("r", encoding="utf-8") as handle:
            first_line = handle.readline().strip()
            if not first_line:
                return None
            header = json.loads(first_line)
            if not isinstance(header, dict):
                return None
            if header.get("_meta") != _expected_meta(include_dirs, chunk_size, overlap):
                return None
            return [Chunk.model_validate_json(line) for line in handle if line.strip()]
    except (OSError, ValueError) as exc:
        logger.warning("Invalid chunk cache at %s (%s); rebuilding.", cache_path, exc)
        return None


def _slice_page_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    step = chunk_size - overlap
    windows: list[str] = []
    start = 0
    while start < len(text):
        window = text[start : start + chunk_size].strip()
        if window:
            windows.append(window)
        if start + chunk_size >= len(text):
            break
        start += step
    return windows


def build_or_load_chunks(
    include_dirs: tuple[str, ...] = DEFAULT_INCLUDE_DIRS,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_OVERLAP,
    rebuild: bool = False,
    cache_path: Path | None = None,
    corpus_root: Path | None = None,
) -> list[Chunk]:
    """Load cached PDF chunks if parameters match, otherwise parse PDFs and persist JSONL."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must satisfy 0 <= overlap < chunk_size.")

    resolved_root = corpus_root if corpus_root is not None else Path(get_path(CORPUS_ROOT_ELEMENT))
    resolved_cache = cache_path if cache_path is not None else Path(get_path(DEFAULT_CACHE_ELEMENT))

    if not rebuild:
        cached = _try_load_cached_chunks(resolved_cache, include_dirs, chunk_size, overlap)
        if cached is not None:
            return cached

    chunks: list[Chunk] = []
    for subdir in include_dirs:
        dir_path = resolved_root / subdir
        if not dir_path.exists():
            logger.warning("Corpus subdirectory does not exist, skipping: %s", dir_path)
            continue
        for pdf_path in sorted(dir_path.rglob("*.pdf")):
            rel_file = pdf_path.relative_to(resolved_root).as_posix()
            try:
                with fitz.open(pdf_path) as doc:
                    for page_num, page in enumerate(doc, start=1):
                        text = page.get_text("text").strip()
                        if not text:
                            continue
                        for window in _slice_page_text(text, chunk_size, overlap):
                            chunks.append(Chunk(file=rel_file, page=page_num, text=window))
            except Exception as exc:
                logger.warning("Failed to parse PDF %s (%s: %s)", rel_file, type(exc).__name__, exc)

    resolved_cache.parent.mkdir(parents=True, exist_ok=True)
    meta_line = json.dumps({"_meta": _expected_meta(include_dirs, chunk_size, overlap)}, ensure_ascii=False)
    with resolved_cache.open("w", encoding="utf-8") as handle:
        handle.write(meta_line + "\n")
        for chunk in chunks:
            handle.write(chunk.model_dump_json() + "\n")

    return chunks


def _normalize_prefix(prefix: str) -> str:
    clean = prefix.strip().rstrip("/")
    root_prefix = f"{CORPUS_ROOT_REL.rstrip('/')}/"
    if clean.startswith(root_prefix):
        return clean[len(root_prefix) :]
    if clean == CORPUS_ROOT_REL.rstrip("/"):
        return "."
    return clean


def _matches_any_prefix(file_path: str, prefixes: list[str]) -> bool:
    for prefix in prefixes:
        clean = _normalize_prefix(prefix)
        if clean == "." or file_path == clean or file_path.startswith(f"{clean}/"):
            return True
    return False


def retrieve(
    query: str,
    chunks: list[Chunk],
    top_k: int = 5,
    allowed_prefixes: list[str] | None = None,
) -> tuple[list[Chunk], int, str | None]:
    """Rank chunks with BM25Okapi and apply optional path prefix masking."""
    if not chunks or top_k <= 0:
        return ([], 0, None)

    tokenized_docs = [tokenize(chunk.text) for chunk in chunks]
    if not any(tokenized_docs):
        return ([], 0, None)

    bm25 = BM25Okapi(tokenized_docs)
    scores = bm25.get_scores(tokenize(query))

    fallback_reason: str | None = None
    if allowed_prefixes is None or "." in allowed_prefixes:
        eligible_indices = list(range(len(chunks)))
    else:
        eligible_indices = [
            idx for idx, chunk in enumerate(chunks) if _matches_any_prefix(chunk.file, allowed_prefixes)
        ]
        if not eligible_indices:
            eligible_indices = list(range(len(chunks)))
            fallback_reason = "empty_prefix_match"

    ranked_indices = sorted(eligible_indices, key=lambda idx: float(scores[idx]), reverse=True)[:top_k]
    return ([chunks[idx] for idx in ranked_indices], len(eligible_indices), fallback_reason)


def _format_context(chunks: list[Chunk]) -> str:
    return "\n\n".join(f"[{chunk.file} p.{chunk.page}]\n{chunk.text}" for chunk in chunks)


def answer_query(
    query: str,
    chunks: list[Chunk],
    client: OpenAI | None = None,
    model: str | None = None,
    top_k: int = 5,
    use_gate: bool = False,
) -> RagResult:
    """Retrieve top-k chunks (optionally gate-filtered) and generate a cited answer."""
    active_client = (
        client if client is not None else create_client(timeout=DEFAULT_GENERATION_TIMEOUT, max_retries=1)
    )
    active_model = model.strip() if model is not None else get_llm_model()

    allowed_prefixes: list[str] | None = None
    if use_gate:
        gate_result = classify_query(query, client=active_client, model=active_model)
        if gate_result.decision in ("reject", "clarify"):
            verb = "rejected" if gate_result.decision == "reject" else "flagged for clarification"
            return RagResult(
                query=query,
                answer=f"Query {verb} by filter gate (reason: {gate_result.reason_category}).",
                chunks=[],
                gate_used=True,
                candidate_count=0,
            )
        allowed_prefixes = gate_result.resolved_files or gate_result.mapped_paths

    top_chunks, candidate_count, fallback_reason = retrieve(
        query,
        chunks,
        top_k=top_k,
        allowed_prefixes=allowed_prefixes,
    )
    if not top_chunks:
        return RagResult(
            query=query,
            answer="No relevant excerpts found in the indexed documents.",
            chunks=[],
            gate_used=use_gate,
            candidate_count=candidate_count,
            gate_fallback_reason=fallback_reason,
        )

    context = _format_context(top_chunks)
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": RAG_SYSTEM_PROMPT},
        {"role": "user", "content": f"Context:\n{context}\n\nQuestion:\n{query}"},
    ]
    response = active_client.chat.completions.create(
        model=active_model,
        messages=messages,
        temperature=0,
        timeout=DEFAULT_GENERATION_TIMEOUT,
    )
    choices = getattr(response, "choices", None) or []
    answer = (choices[0].message.content or "").strip() if choices else ""

    return RagResult(
        query=query,
        answer=answer,
        chunks=top_chunks,
        gate_used=use_gate,
        candidate_count=candidate_count,
        gate_fallback_reason=fallback_reason,
    )
