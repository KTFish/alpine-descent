"""Minimal BM25 PDF retrieval and cited RAG baseline over SFS product documents."""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from pathlib import Path
from typing import Literal

import fitz
from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel
from rank_bm25 import BM25Okapi
from resources import get_path
from src.doc_mapper import CORPUS_ROOT_ELEMENT, CORPUS_ROOT_REL
from src.gate import classify_query, create_client, get_llm_model
from src.kev_gate import classify_query_kev

logger = logging.getLogger(__name__)

DEFAULT_INCLUDE_DIRS: tuple[str, ...] = (
    "Catalogues",
    "Product Sheets",
    "Operating instructions",
    "Hardboard recommendations",
    "isoweld Pull-through Values",
    "Partial safety factors Ym",
    "DoPs",
    "ETA",
    "FM CoC documents",
    "EPDs",
    "Warranties",
    "FR Infos",
)
DEFAULT_CHUNK_SIZE = 1200
DEFAULT_OVERLAP = 200
DEFAULT_CACHE_ELEMENT = "processed/bm25_chunks.jsonl"
DEFAULT_SQLITE_PATH = Path("index/sfs.sqlite")
DEFAULT_GENERATION_TIMEOUT = 30.0
DEFAULT_KEV_ALPHA = 2.0

_TOKEN_RE = re.compile(r"[^\W_]+(?:[-.,][^\W_]+)*", re.UNICODE)
_SUBTOKEN_SPLIT_RE = re.compile(r"[-.,]+")
_EXACT_ID_RE = re.compile(r"\b\d{6,7}\b")
_QUERY_LENGTH_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(mm|cm)\b", re.IGNORECASE)

RAG_SYSTEM_PROMPT = (
    "You are the SFS flat-roof fastening technical assistant. "
    "The provided excerpts come from SFS Flat Roofing (FR) technical documentation covering: "
    "Fasteners (metal screws), Sleeves (plastic tubes preventing thermal bridging/crushing), "
    "Stress Plates (flat washers distributing load on roof insulation/membranes), "
    "isoweld (induction-welding system bonding coated stress plates through the membrane without puncturing it), "
    "installation tools, DoPs (Declarations of Performance: EU/CE mechanical strength, "
    "corrosion, and fire/load ratings), "
    "ETA (European Technical Assessment approvals), FM CoC (FM Approvals wind-uplift/fire compliance), "
    "EPDs (Environmental Product Declarations), Partial safety factors (Ym for wind-uplift fastener counts), "
    "and FR Infos (Flat Roofing technical bulletins, product updates, and manuals). "
    "Answer the user's question in complete sentences (never key-value labels or bullet fragments) "
    "using ONLY the provided document excerpts. "
    "Cite every factual claim inline by copying the exact bracketed header from the supporting excerpt "
    "(for example, [ExampleFolder/XYZ-99_Datasheet_V0.pdf p.99]), "
    "even when reporting partial information. "
    "Never approximate, interpolate, or substitute a material number or specification from a nearby size or length; "
    "if the exact requested value is not explicitly listed, state that clearly and report the available range "
    "(e.g., if asked for XYZ-99 in 320 mm and the table only lists 35–300 mm, state that 320 mm is not available "
    "and do not give any material number). "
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


def _format_page_tables(page: fitz.Page) -> list[str]:
    """Extract PDF tables on a page as Markdown tables, forward-filling merged PU cells."""
    md_tables: list[str] = []
    for table in page.find_tables().tables:
        raw_rows = table.extract()
        if not raw_rows or len(raw_rows) < 2:
            continue
        num_cols = max(len(r) for r in raw_rows)
        norm_rows = [
            [(cell or "").replace("\n", " ").strip() for cell in (r + [None] * (num_cols - len(r)))] for r in raw_rows
        ]
        # Drop columns that are empty across every row
        keep_cols = [c for c in range(num_cols) if any(row[c] for row in norm_rows)]
        if not keep_cols:
            continue
        rows = [[row[c] for c in keep_cols] for row in norm_rows]
        # Forward-fill merged packaging unit (PU) cells down data rows
        for col_idx, header_cell in enumerate(rows[0]):
            if header_cell.upper() == "PU":
                last_val = ""
                for row in rows[1:]:
                    if row[col_idx]:
                        last_val = row[col_idx]
                    elif last_val:
                        row[col_idx] = last_val
        header_line = "| " + " | ".join(rows[0]) + " |"
        sep_line = "| " + " | ".join("---" for _ in rows[0]) + " |"
        body_lines = ["| " + " | ".join(r) + " |" for r in rows[1:]]
        md_tables.append("\n".join([header_line, sep_line, *body_lines]))
    return md_tables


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
                        if rel_file.startswith("Product Sheets/"):
                            md_tables = _format_page_tables(page)
                            if md_tables:
                                tables_block = "\n\n".join(md_tables)
                                text = f"{text}\n\n{tables_block}" if text else tables_block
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


def load_chunks_from_sqlite(
    sqlite_path: Path = DEFAULT_SQLITE_PATH,
    searchable_only: bool = True,
    latest_only: bool = True,
) -> list[Chunk]:
    """Load pre-ingested chunks from an SFS SQLite index database."""
    if not sqlite_path.exists():
        raise FileNotFoundError(f"SQLite index not found: {sqlite_path}")

    query = """
        SELECT d.file_paths, c.page, c.heading, c.text
        FROM chunks c
        JOIN documents d ON c.doc_id = d.doc_id
        WHERE (? = 0 OR c.searchable = 1)
          AND (? = 0 OR d.is_latest = 1)
        ORDER BY d.doc_id, c.page, c.chunk_id
    """
    chunks: list[Chunk] = []
    with sqlite3.connect(sqlite_path) as conn:
        for file_paths_json, page, heading, text in conn.execute(
            query, (int(searchable_only), int(latest_only))
        ):
            if not text or not str(text).strip():
                continue
            file_paths = json.loads(file_paths_json) if file_paths_json else []
            if not file_paths:
                continue
            rel_file = str(file_paths[0])
            clean_heading = str(heading).strip() if heading else ""
            clean_text = str(text).strip()
            full_text = f"{clean_heading}\n{clean_text}" if clean_heading else clean_text
            page_num = int(page) if page is not None else 1
            chunks.append(Chunk(file=rel_file, page=page_num, text=full_text))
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
    scope_weights: dict[str, float] | None = None,
    alpha: float = DEFAULT_KEV_ALPHA,
    use_heuristics: bool = True,
) -> tuple[list[Chunk], int, str | None]:
    """Rank chunks with BM25Okapi, optional path prefix masking, and optional Kev soft-boost."""
    if not chunks or top_k <= 0:
        return ([], 0, None)

    tokenized_docs = [tokenize(chunk.text) for chunk in chunks]
    if not any(tokenized_docs):
        return ([], 0, None)

    bm25 = BM25Okapi(tokenized_docs)
    raw_scores = bm25.get_scores(tokenize(query))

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

    boosted_scores: dict[int, float] = {}
    if scope_weights:
        weight_items = list(scope_weights.items())
        for idx in eligible_indices:
            file_rel = chunks[idx].file
            matched_weight = max(
                (w for key, w in weight_items if _matches_any_prefix(file_rel, [key])),
                default=0.0,
            )
            boosted_scores[idx] = float(raw_scores[idx]) * (1.0 + alpha * matched_weight)
    else:
        for idx in eligible_indices:
            boosted_scores[idx] = float(raw_scores[idx])

    if not use_heuristics:
        ranked_indices = sorted(
            eligible_indices,
            key=lambda idx: boosted_scores[idx],
            reverse=True,
        )[:top_k]
        return ([chunks[idx] for idx in ranked_indices], len(eligible_indices), fallback_reason)

    def _is_product_sheet_hit(idx: int) -> bool:
        return chunks[idx].file.startswith("Product Sheets/") and boosted_scores[idx] > 0.0

    exact_ids = _EXACT_ID_RE.findall(query)
    if exact_ids:
        exact_patterns = [re.compile(rf"\b{re.escape(id_val)}\b") for id_val in exact_ids]
        exact_set = {idx for idx in eligible_indices if any(pat.search(chunks[idx].text) for pat in exact_patterns)}
        ranked_indices = sorted(
            eligible_indices,
            key=lambda idx: (
                idx in exact_set,
                chunks[idx].file.startswith("Product Sheets/"),
                boosted_scores[idx],
            ),
            reverse=True,
        )[:top_k]
    else:
        ranked_indices = sorted(
            eligible_indices,
            key=lambda idx: (_is_product_sheet_hit(idx), boosted_scores[idx]),
            reverse=True,
        )[:top_k]
    return ([chunks[idx] for idx in ranked_indices], len(eligible_indices), fallback_reason)


def _format_context(chunks: list[Chunk]) -> str:
    return "\n\n".join(f"[{chunk.file} p.{chunk.page}]\n{chunk.text}" for chunk in chunks)


def _extract_table_lengths_mm(chunks: list[Chunk]) -> list[int]:
    """Collect sorted unique integer lengths (mm) from Markdown `L mm` table columns."""
    lengths: set[int] = set()
    for chunk in chunks:
        l_col: int | None = None
        for raw_line in chunk.text.splitlines():
            line = raw_line.strip()
            if not (line.startswith("|") and line.endswith("|")):
                l_col = None
                continue
            cells = [c.strip() for c in line[1:-1].split("|")]
            if l_col is None:
                for idx, cell in enumerate(cells):
                    if cell.lower() == "l mm":
                        l_col = idx
                        break
                continue
            if all(set(c) <= {"-", " "} for c in cells):
                continue
            if l_col < len(cells) and cells[l_col].isdigit():
                lengths.add(int(cells[l_col]))
    return sorted(lengths)


def _build_length_verification_note(query: str, chunks: list[Chunk]) -> str | None:
    """Build a deterministic length-range verification note when query specifies mm/cm lengths."""
    req_mm: list[int] = []
    for num_str, unit in _QUERY_LENGTH_RE.findall(query):
        val = float(num_str.replace(",", "."))
        mm_val = int(round(val * 10)) if unit.lower() == "cm" else int(round(val))
        if mm_val not in req_mm:
            req_mm.append(mm_val)
    if not req_mm:
        return None

    table_lengths = _extract_table_lengths_mm(chunks)
    if not table_lengths:
        return None

    missing = [val for val in req_mm if val not in table_lengths]
    if missing:
        missing_str = ", ".join(f"{val} mm" for val in missing)
        avail_str = f"{table_lengths[0]}–{table_lengths[-1]} mm ({', '.join(str(v) for v in table_lengths)})"
        return (
            f"VERIFICATION: Requested length(s) {missing_str} are NOT present in the retrieved L mm table(s). "
            f"Available lengths are {avail_str}. Do NOT invent or substitute a material number for {missing_str}; "
            "state clearly that the requested length is unavailable and report the available range."
        )
    if any(unit.lower() == "cm" for _, unit in _QUERY_LENGTH_RE.findall(query)):
        converted = ", ".join(f"{val} mm" for val in req_mm)
        return f"VERIFICATION: Converted requested length to {converted}; include {converted} in your answer."
    return None


def _resolve_alpha(alpha: float | None) -> float:
    if alpha is not None:
        return alpha
    raw = os.getenv("KEV_GATE_ALPHA", "").strip()
    if not raw:
        return DEFAULT_KEV_ALPHA
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_KEV_ALPHA


def answer_query(
    query: str,
    chunks: list[Chunk],
    client: OpenAI | None = None,
    model: str | None = None,
    top_k: int = 5,
    use_gate: bool = False,
    gate_mode: Literal["none", "keera", "kev"] | None = None,
    alpha: float | None = None,
    kev_tau: float | None = None,
    use_heuristics: bool = True,
) -> RagResult:
    """Retrieve top-k chunks (optionally gate-filtered or Kev soft-boosted) and generate a cited answer."""
    active_client = client if client is not None else create_client(timeout=DEFAULT_GENERATION_TIMEOUT, max_retries=1)
    active_model = model.strip() if model is not None else get_llm_model()

    resolved_mode: Literal["none", "keera", "kev"] = (
        gate_mode if gate_mode is not None else ("keera" if use_gate else "none")
    )
    allowed_prefixes: list[str] | None = None
    scope_weights: dict[str, float] | None = None

    if resolved_mode == "keera":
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
    elif resolved_mode == "kev":
        gate_result = classify_query_kev(query, tau=kev_tau)
        if gate_result.decision in ("reject", "clarify"):
            verb = "rejected" if gate_result.decision == "reject" else "flagged for clarification"
            return RagResult(
                query=query,
                answer=f"Query {verb} by filter gate (reason: {gate_result.reason_category}).",
                chunks=[],
                gate_used=True,
                candidate_count=0,
            )
        scope_weights = gate_result.scope_weights

    top_chunks, candidate_count, fallback_reason = retrieve(
        query,
        chunks,
        top_k=top_k,
        allowed_prefixes=allowed_prefixes,
        scope_weights=scope_weights,
        alpha=_resolve_alpha(alpha),
        use_heuristics=use_heuristics,
    )
    if not top_chunks:
        return RagResult(
            query=query,
            answer="No relevant excerpts found in the indexed documents.",
            chunks=[],
            gate_used=resolved_mode != "none",
            candidate_count=candidate_count,
            gate_fallback_reason=fallback_reason,
        )

    context = _format_context(top_chunks)
    verification_note = _build_length_verification_note(query, top_chunks)
    user_content = f"Context:\n{context}"
    if verification_note:
        user_content += f"\n\n{verification_note}"
    user_content += f"\n\nQuestion:\n{query}"
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": RAG_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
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
        gate_used=resolved_mode != "none",
        candidate_count=candidate_count,
        gate_fallback_reason=fallback_reason,
    )
