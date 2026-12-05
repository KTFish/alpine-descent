# SFS PDF Retrieval Baseline

*   **Author:** Jan Karaś
*   **Status:** Proposed
*   **Date:** 2026-12-04

--------------------------------------------------------------------------------

## Overview

This document defines a minimal lexical retrieval baseline over an initial subset of `resources/raw/SFS_HackApertus_Basel_2026`—specifically `Catalogues/` and `Product Sheets/`. It extracts selectable text per page, splits pages into overlapping character windows, ranks chunks with a single unified BM25 index across languages, and passes the top-$k$ chunks to `apertus-v1-5-8b` via the existing OpenAI-compatible LLM gateway (`src/gate.py`) for cited answers. The purpose is to establish a fast, reproducible, CPU-only floor before evaluating heavier parsers, dense embeddings, or vector databases.

## The Problem

The SFS knowledge assistant must answer technical questions across 621 heterogeneous PDFs, including product sheets, Declarations of Performance (DoPs), European Technical Assessments (ETAs), Environmental Product Declarations (EPDs), operating instructions, warranties, and multilingual catalogues (DE, FR, IT, EN).

Without a simple baseline:
1. There is no quantitative floor to measure whether complex PDF parsers (e.g., table-aware or vision-language extraction), dense vector search, or the two-stage pre-retrieval filter gate (`src/gate.py`) improve retrieval quality.
2. Iterating on retrieval and prompting is slow if PDFs are re-parsed on every run or require GPU/heavy ML dependencies that cannot run locally on Intel macOS (`x86_64`).

## Goals

*   **Scoped fast local execution**: Parse the initial subset (`Catalogues/` and `Product Sheets/` under `resources/raw/SFS_HackApertus_Basel_2026`) and build a retrieval index on CPU using `pymupdf` and `rank-bm25` (pure Python/`numpy` and `x86_64` wheels, no `torch` or GPU dependency, compatible with Intel macOS), keeping the input directories configurable for later expansion.
*   **Cached chunk provenance**: Persist extracted text chunks with relative file path and page number metadata so repeated runs load from disk without re-parsing PDFs, and invalidate the cache when build parameters change.
*   **Gate-integrated retrieval modes**: Support running BM25 across the indexed subset as well as pre-filtered using `src.gate.classify_query`, recording fallback reasons when gate routes point outside the initial 2-folder subset.
*   **Cited baseline answers (`apertus-v1-5-8b`)**: Feed top-$k$ retrieved chunks into `apertus-v1-5-8b` via `src.gate.create_client()` / `get_llm_model()` so end-to-end RAG answers include file and page citations.

## Non-Goals

*   OCR or layout/table reconstruction for scanned or image-only PDF pages.
    *   *Accepted failure modes*: (1) image-only/scanned pages return empty text from `pymupdf` and are silently skipped; (2) multi-column catalogues and spec tables can extract out of row/column alignment, separating product codes from their numerical values; (3) fixed-size character windows can split table headers from their rows.
*   Language-specific BM25 indices or cross-lingual query translation (the baseline uses a single unified BM25 index across `DE`, `FR`, `IT`, and `EN` as an accepted limitation).
*   Formal quantitative evaluation or benchmark scoring (deferred to a later stage; this phase focuses on delivering a runnable end-to-end pipeline).
*   Dense embeddings, cross-encoder reranking, or external vector databases.
*   Ingesting the remaining `resources/raw/SFS_HackApertus_Basel_2026` folders (DoPs, ETAs, EPDs, Operating instructions, Warranties, French technical info sheets / `FR Infos`) or non-PDF files (`.xlsx`, `.txt`) in this initial pass.
*   Production HTTP API, chat UI, or deployment infrastructure.

## Technical Plan (Architecture)

The baseline pipeline is split into three stages—cached PDF chunking, in-memory BM25 retrieval (with optional pre-filtering from `src.gate.classify_query`), and cited generation via `apertus-v1-5-8b`—plus a CLI entrypoint.

```text
  resources/raw/SFS_HackApertus_Basel_2026/{Catalogues,Product Sheets}/**/*.pdf
         │
         ▼  (1) Cached page-text extraction & overlapping windowing
  resources/processed/bm25_chunks.jsonl  (manifest + {file, page, text})
         │
         ▼  (2) Optional src.gate.classify_query() -> FilterResult
         │      ├─ decision in ("reject", "clarify") -> short-circuit (no LLM call)
         │      └─ decision == "handle" -> BM25Okapi over corpus + prefix mask
         ▼
  Top-k chunks formatted with [file p.page] citations
         │
         ▼  (3) src.gate.create_client() -> apertus-v1-5-8b (temperature=0)
  RagResult (answer, chunks, gate_used, candidate_count, gate_fallback_reason)
```

### Components & Data Contracts

1. **Chunk Builder & Cache (`src/rag.py`)**:
   *   Resolves the corpus root using `CORPUS_ROOT_ELEMENT` (`src/doc_mapper.py`) and `resources.get_path(...)` (`resources.py`), walking `Catalogues/` and `Product Sheets/` deterministically.
   *   Extracts selectable text per 1-indexed page, skips empty pages, logs and skips unreadable/corrupt PDFs, and slices text into overlapping character windows.
   *   Stores `Chunk(file: str, page: int, text: str)` where `file` is a POSIX path relative to the corpus root (matching `FilterResult.mapped_paths` / `resolved_files`), persisted to `resources/processed/bm25_chunks.jsonl` alongside a first-line metadata manifest (`include_dirs`, `chunk_size`, `overlap`) so parameter changes automatically trigger a rebuild.

2. **Lexical Retriever & Gate Integration (`src/rag.py`)**:
   *   Uses Unicode-aware tokenization that preserves compound product codes/standards (e.g., `IF240-C-M`, `BS-6,1`, `ETA 23-0859`) and non-ASCII characters (`ä`, `ö`, `ü`, `ß`, `é`, `à`) in `DE`/`FR`/`IT` catalogues.
   *   Builds `BM25Okapi` once over the loaded corpus and applies `allowed_prefixes` as a post-scoring candidate mask so subset IDF is not distorted.
   *   When `use_gate=True`, calls `src.gate.classify_query(query, client=client, model=model)`:
       *   If `decision in ("reject", "clarify")`, short-circuits without retrieval or LLM generation, returning `chunks=[]`, `candidate_count=0`, and the gate's message.
       *   If `decision == "handle"`, prefers `resolved_files` when non-empty, otherwise uses `mapped_paths` (treating `["."]` as unfiltered). If zero chunks match the prefixes (e.g., queries routed outside `Catalogues/` and `Product Sheets/`), falls back to scoring all indexed chunks and sets `gate_fallback_reason="empty_prefix_match"`.

3. **Answer Generation (`src/rag.py`)**:
   *   Reuses `src.gate.create_client()` and `src.gate.get_llm_model()` (configured via `.env` `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_NAME`), using a dedicated generation timeout (`30.0s`) and `temperature=0`.
   *   Formats the top-`k` chunks as `[<file> p.<page>]\n<text>` and instructs the model to answer only from the provided context and cite `[file p.page]`. Returns `RagResult(query, answer, chunks, gate_used, candidate_count, gate_fallback_reason)`.

4. **CLI Runner (`scripts/run_rag.py`)**:
   *   Exposes a command-line script accepting `--query`, `--top-k`, `--use-gate`, and `--rebuild-cache`.

5. **Dependencies (`pyproject.toml`, `uv.lock`)**:
   *   Adds `pymupdf` and `rank-bm25` (both CPU-only with `x86_64` macOS support) and `[[tool.mypy.overrides]]` for untyped third-party imports under `strict = true`.

## Alternatives Considered

### Alternative A: Dense Embeddings + Vector Store (e.g., `sentence-transformers` + FAISS/Chroma)

*   **Pros**: Handles semantic paraphrases and cross-lingual queries (`DE`/`FR`/`IT` catalogues queried in English) better than lexical matching.
*   **Cons**: Requires local `torch` or external embedding API calls, index persistence management, and longer setup time. On Intel macOS (`x86_64`), `torch > 2.2` cannot be installed locally, complicating local development.
*   **Reason for Rejection**: Adds heavy ML/infrastructure dependencies before a minimal lexical floor exists to justify the added complexity.

### Alternative B: Raw Keyword / `collections.Counter` Overlap (No `rank-bm25`)

*   **Pros**: Zero extra retrieval dependencies beyond the Python standard library.
*   **Cons**: No inverse document frequency (IDF) weighting and no chunk-length normalization, so high-frequency domain words (`SFS`, `fastener`, `roof`) overwhelm rare product codes and longer chunks outscore concise matches due to unnormalized term counts.
*   **Reason for Rejection**: `rank-bm25` is a single pure-Python/`numpy` package that provides IDF weighting and document-length normalization.

### Alternative C: Layout/Table-Aware or VLM PDF Parsing (e.g., Docling / Marker)

*   **Pros**: Preserves multi-column reading order and table row/column structure in `Catalogues/` and `Product Sheets/`, and can OCR scanned pages.
*   **Cons**: Slower per-PDF processing and heavier model/runtime dependencies, delaying the first runnable end-to-end pipeline.
*   **Reason for Rejection**: Deferred to a follow-up phase so it can be compared directly against this fast `pymupdf` baseline.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Target Files to Create/Modify

#### 1. [`pyproject.toml`](../../pyproject.toml) and [`uv.lock`](../../uv.lock) (Modify)

*   **Type / Scope**: Dependency and type-checking configuration.
*   **Proposed Changes**:
    *   Add `pymupdf` and `rank-bm25` to `project.dependencies` via `uv add pymupdf rank-bm25` so both CPU-only packages are locked and available in `.venv`.
    *   Add `[[tool.mypy.overrides]]` with `module = ["rank_bm25", "fitz"]` and `ignore_missing_imports = true` so `mypy` (`strict = true`) passes. (No `.gitignore` change needed because `resources/` is already ignored.)

#### 2. [`src/rag.py`](../../src/rag.py) (Create)

*   **Type / Scope**: Core Python retrieval and generation module (strictly typed for `mypy`).
*   **Proposed Changes**:
    *   Define Pydantic models:
        *   `Chunk(file: str, page: int, text: str)`
        *   `RagResult(query: str, answer: str, chunks: list[Chunk], gate_used: bool, candidate_count: int, gate_fallback_reason: str | None = None)`
    *   `tokenize(text: str) -> list[str]`: Unicode-aware lowercase tokenization preserving compound identifiers (`IF240-C-M`, `BS-6,1`) alongside split subtokens and non-ASCII letters (`ä`, `ö`, `ü`, `ß`, `é`, `à`).
    *   `build_or_load_chunks(include_dirs: tuple[str, ...] = ("Catalogues", "Product Sheets"), chunk_size: int = 1200, overlap: int = 200, rebuild: bool = False, cache_path: Path | None = None, corpus_root: Path | None = None) -> list[Chunk]`:
        *   Default `corpus_root` to `Path(resources.get_path(CORPUS_ROOT_ELEMENT))` (reusing `CORPUS_ROOT_ELEMENT` from `src.doc_mapper`) and `cache_path` to `Path(resources.get_path("processed/bm25_chunks.jsonl"))`.
        *   If `cache_path` exists and `rebuild=False`, verify its first-line JSON manifest (`{"_meta": {"include_dirs": ..., "chunk_size": ..., "overlap": ...}}`); if it matches, return the cached `Chunk` records.
        *   Otherwise, call `cache_path.parent.mkdir(parents=True, exist_ok=True)`, walk `sorted(dir_path.rglob("*.pdf"))` for each `include_dirs` subfolder, extract `page.get_text("text").strip()` per 1-indexed page with `fitz.open` (catching/logging per-PDF exceptions), slice into `chunk_size` windows stepping by `chunk_size - overlap`, store `file = pdf_path.relative_to(corpus_root).as_posix()`, and write the manifest + JSONL chunks.
    *   `retrieve(query: str, chunks: list[Chunk], top_k: int = 5, allowed_prefixes: list[str] | None = None) -> tuple[list[Chunk], int, str | None]`:
        *   Return `([], 0, None)` immediately if `chunks` is empty or all tokenized docs are empty (guarding `BM25Okapi([])`).
        *   Build `BM25Okapi` once over all `chunks`, determine eligible indices matching `allowed_prefixes` (treating `None` or `["."]` as all indices; falling back to all indices with `fallback_reason="empty_prefix_match"` if zero match), and return `(top_k_chunks, len(eligible_indices), fallback_reason)`.
    *   `answer_query(query: str, chunks: list[Chunk], client: OpenAI | None = None, model: str | None = None, top_k: int = 5, use_gate: bool = False) -> RagResult`:
        *   Default `client` via `src.gate.create_client(timeout=30.0)` and `model` via `src.gate.get_llm_model()`.
        *   If `use_gate=True`, call `src.gate.classify_query(query, client=client, model=model)`:
            *   If `decision in ("reject", "clarify")`, short-circuit and return `RagResult(query=query, answer=result.clarification_question or result.reasoning or f"Query {result.decision}ed by filter gate.", chunks=[], gate_used=True, candidate_count=0)`.
            *   Otherwise set `allowed_prefixes = result.resolved_files or result.mapped_paths`.
        *   Call `retrieve(...)`, format the `top_k` chunks as `[<file> p.<page>]\n<text>`, call `client.chat.completions.create(model=model, temperature=0, ...)` (guarding `message.content or ""`), and return `RagResult`.

#### 3. [`scripts/run_rag.py`](../../scripts/run_rag.py) (Create)

*   **Type / Scope**: CLI runner script.
*   **Proposed Changes**: Parse `--query` (required), `--top-k` (default `5`), `--use-gate` (flag), and `--rebuild-cache` (flag); call `build_or_load_chunks` and `answer_query`, and print the generated answer followed by the retrieved `[file p.page]` sources.

#### 4. [`tests/test_rag.py`](../../tests/test_rag.py) (Create)

*   **Type / Scope**: Unit tests.
*   **Proposed Changes**:
    *   Verify `tokenize` preserves compound product codes (`IF240-C-M`, `BS-6,1`) and non-ASCII characters.
    *   Verify `build_or_load_chunks` with a synthetic single-page PDF in `tmp_path` (`corpus_root=tmp_path`), checking overlap, POSIX relative paths, manifest invalidation on parameter change, and JSONL reload.
    *   Verify `retrieve` ranking order, empty-corpus guard, `allowed_prefixes` masking, and `empty_prefix_match` fallback.
    *   Verify `answer_query` with mocked `OpenAI` and `classify_query` covering normal retrieval, `reject`/`clarify` short-circuiting, and `resolved_files` vs. `mapped_paths`.

### Verification Plan

*   **Unit Tests**: Run `uv run pytest`; expected outcome is all existing `tests/test_gate.py` and new `tests/test_rag.py` tests pass.
*   **Static Analysis & Linting**: Run `uv run ruff check src tests scripts` and `uv run mypy src tests scripts`; expected outcome is both pass.
*   **End-to-End Smoke Run**: Run `uv run python scripts/run_rag.py --query "What is the length range of SFS fasteners for flat roofs?"`; expected outcome is `resources/processed/bm25_chunks.jsonl` is created, chunks are retrieved from `Catalogues/` or `Product Sheets/`, and a cited answer is returned from `apertus-v1-5-8b`.

### Benchmark Latency

*   **Per-query processing latency (34 queries, `use_gate=True`, `top_k=5`):** `avg=1.72s`, `std=0.86s`, `median=1.42s` (`23/34` passed, `67.6%`), measured on commit `20cab32` via `uv run python scripts/benchmark.py` (default dataset: `resources/processed/benchmarks/product_questions.jsonl`).

--------------------------------------------------------------------------------

*Drafted with EGM (Elephant-Goldfish Method)*
