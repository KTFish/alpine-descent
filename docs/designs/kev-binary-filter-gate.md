# Kev-8B Predicate Gate and Soft-Routing Prior

*   **Author:** Jan Karaś
*   **Status:** Draft
*   **Date:** 2026-12-04

--------------------------------------------------------------------------------

## Overview

The Kev-8B Predicate Gate (`src/kev_gate.py`) provides a self-hosted pre-retrieval filter gate for the SFS Group Schweiz AG (SFS) flat-roof RAG pipeline over 819 documents (`DE / EN / FR / IT`) under `resources/raw/SFS_HackApertus_Basel_2026/`.

Built on [jaredpalmer/kev](https://github.com/jaredpalmer/kev) (`@0588f85`) with the [parlamentsthemen Apertus patch](https://github.com/prakash-aryan/parlamentsthemen/blob/aea17bce503eac75d19a5b8b30f3c2e1bbe17ac5/technical_report.md) (`apertus.patch`), the model trains a rank-16 LoRA adapter and `<decide>` / `</opt>` pointer head from scratch on `Apertus-v1.5-8B` via `kev.train`. At inference time, `kev.serve` (`POST /v1/systemone`, configured via `KEV_ENDPOINT_URL`) prefills the user query once into KV cache and evaluates both early-gate routing and granular scope predicates in one request:

1.  **Group A (Early-Gate `choice` Card):** Evaluates one mutually exclusive 6-way `choice` question (`technical`, `commercial`, `wind_calc`, `out_of_portfolio`, `off_topic`, `underspecified`).
2.  **Groups B and C (Scope and Retrieval `noul` Cards):** Evaluates 15 binary yes/no (`noul`) predicates covering product families (`fastener`, `sleeve`, `stress_plate`, `isoweld`, `tools`, `sika`, `system_overview`) and document classes (`catalogues`, `operating_instructions`, `warranties`, `compliance_dop_eta`, `fm_coc_epd`, `hardboard`, `safety_factors_ym`, `fr_infos`).

`src/kev_gate.py` returns the canonical `FilterResult` contract from [src/gate.py](../../src/gate.py), extended with `scope_weights: dict[str, float]` computed by [src/doc_mapper.py](../../src/doc_mapper.py). Positive scope cards combine by union as a soft multiplicative score boost for downstream retrieval, while falling back to `1.0` (baseline full-corpus search) when all scope cards fall below threshold `tau`. Inside per-SKU directories (`PER_SKU_DIRS`), the boost is restricted to files matching extracted `Q6` product-code tokens (`extract_identifiers`). Gate selection is explicit: when configured for Kev, the pipeline waits on `KEV_ENDPOINT_URL` and raises `KevServiceError` without falling back to the Keera gateway (`gateway.keera.ch`).

--------------------------------------------------------------------------------

## The Problem

The current Keera-gateway filter ([src/gate.py](../../src/gate.py)) leaves three operational gaps:

1.  **Gateway and Sequential Latency Limits:** The Keera gateway (`gateway.keera.ch`) cannot serve custom LoRA adapters or Kev prompt cards, and [src/gate.py](../../src/gate.py) V2 requires two sequential tool-call round-trips (`Stage 1 -> Stage 2`) on `apertus-v1-5-8b`.
2.  **Candidate Expansion vs. Hard-Filter Recall Loss:** Three folders (`FR Infos` flat-roof bulletins: 322 files; `Warranties`: 227 files; `DoPs` Declarations of Performance: 101 files) make up 650 of 819 files. Passing an unfiltered union into retrieval expands candidate sets, whereas hard-filtering out folders when a classifier misses a predicate causes silent false negatives.
3.  **Deterministic Domain Rules:** Deterministic `Q6` identifier extraction (Stage 2's regex extraction of product codes, system families, board brands, and query language), exact material-number pinning, and length-table verification need one canonical module ([src/doc_mapper.py](../../src/doc_mapper.py)) so the gate and downstream retrieval share the same implementation.

--------------------------------------------------------------------------------

## Goals

*   **KV-Cached Single-Request Evaluation via `kev.serve`:** Prefill the query once and evaluate 1 Group A `choice` card plus 15 Group B and C `noul` cards in one `POST /v1/systemone` call against `KEV_ENDPOINT_URL`.
*   **Train Pointer Head and LoRA Adapter via `kev.train`:** Train the `<decide>` / `</opt>` pointer head and rank-16 LoRA adapter from scratch on `Apertus-v1.5-8B` using balanced 4-language (`DE / EN / FR / IT`) question-to-label pairs, keeping the held-out `test_5` benchmark split untouched.
*   **Scoped Nested Union and Soft-Boost Routing:** Combine positive scope cards by union into `FilterResult.scope_weights`, restricting `PER_SKU_DIRS` boosts by extracted `product_codes` and falling back to a `1.0` multiplier when all scope cards are below `tau`.
*   **Canonical `FilterResult` and `doc_mapper.py` Reuse:** Conform `src/kev_gate.py` to `FilterResult` and reuse [src/doc_mapper.py](../../src/doc_mapper.py) for path mappings and `Q6` identifier extraction (adding system-family matching for `isofast`, `isotak`, and `isoweld`).
*   **4-Language Calibration (`ECE <= 0.05`):** Use disjoint train, temperature-calibration, `alpha`/`tau`-tuning, and locked `test_5` splits with `kev`'s built-in calibration utilities.
*   **Explicit Backend Selection (No Hidden Failover):** Configure either `src/kev_gate.py` (`KEV_ENDPOINT_URL`) or [src/gate.py](../../src/gate.py) (Keera) explicitly; raise `KevServiceError` if `KEV_ENDPOINT_URL` is unreachable.

--------------------------------------------------------------------------------

## Non-Goals

*   **Replacing Deterministic Identifier and Length Checks:** `Q6` SKU/system/board extraction, exact material-number pinning, and table-length verification remain authoritative.
*   **Rebuilding `kev.serve` or `kev.train`:** Upstream [jaredpalmer/kev](https://github.com/jaredpalmer/kev) handles GPU serving, KV-cache sharing, batching, calibration, and LoRA training.
*   **Serving via Keera Gateway:** The Kev model targets `KEV_ENDPOINT_URL` on a dedicated GPU host, not `gateway.keera.ch`.
*   **Training on SFS Document Text:** Training records contain only question-to-label pairs.

--------------------------------------------------------------------------------

## Open Questions

*   **Exact `alpha` and `tau` Tuning:** Optimal soft-boost weight `alpha` and uncertainty floor `tau` must be tuned on the disjoint dev split once retrieval integration (`feat/retrieval-baseline`) is merged.
*   **`apertus.patch` Pinning on `kev@0588f85`:** Verify whether the upstream `parlamentsthemen` `apertus.patch` (authored against `kev@1f04cfa`) applies cleanly to `kev@0588f85` or requires a minor rebase.

--------------------------------------------------------------------------------

## Critical User Journeys (CUJs)

### CUJ 1: Technical Query with SKU and Doc-Class Intent (Nested Boost)

*   **Given**: An SFS engineer asks *"Does fastener BS-6,1 have a 20-year warranty?"* in `DE`, `EN`, `FR`, or `IT`.
*   **When**: [src/doc_mapper.py](../../src/doc_mapper.py) extracts `BS-6,1` (`product_codes`), and `src/kev_gate.py` calls `POST $KEV_ENDPOINT_URL/v1/systemone` (returning Group A `technical`, `about_fastener = 0.94`, `needs_warranty = 0.91`).
*   **Then**: `FilterResult.scope_weights` assigns `[0.0, 1.0]` weights (`0.94` / `0.91`) only to `BS-6,1`-matched files in `Product Sheets/02 Fasteners` and `Warranties/*/Fasteners` (leaving unrelated warranties unboosted), and downstream retrieval applies `1.0 + alpha * matched_weight` under a `top_k` page cutoff.

### CUJ 2: Implicit or General Query (All Scope Cards Uncertain -> Full-Corpus Fallback)

*   **Given**: An engineer asks a broad or implicit technical question where all binary `noul` scope cards score below `tau`.
*   **When**: Group A returns `technical`, and no `Q6` product code or system family is extracted.
*   **Then**: `FilterResult.scope_weights` is empty (`{}`), so downstream retrieval uses a `1.0` multiplier across all 819 documents, preserving baseline full-corpus recall with no gate-induced recall loss.

### CUJ 3: Out-of-Scope or Underspecified Query (Calibrated Early Exit)

*   **Given**: An engineer asks for pricing, wind-load calculations, or uses generic nouns without any product code, system family, or board brand (for example, *"Passt die Tülle auf unsere Schraube?"*, benchmark case `FS-036`).
*   **When**: Group A `choice` predicts non-technical mass `1.0 - p_technical >= 0.90` (selecting `argmax` among `commercial | wind_calc | out_of_portfolio | off_topic | underspecified`), and [src/doc_mapper.py](../../src/doc_mapper.py) detects no product code, system family, or board brand overriding `underspecified`.
*   **Then**: `src/kev_gate.py` returns `FilterResult(decision="reject" | "clarify")` without running retrieval.

### CUJ 4: GPU Host Unreachable (Explicit Error, No Hidden Fallback)

*   **Given**: The pipeline is configured to use `src/kev_gate.py` and `KEV_ENDPOINT_URL` is unreachable or exceeds the configured request timeout after transient retries.
*   **When**: `src/kev_gate.py` fails to get a valid response from `POST $KEV_ENDPOINT_URL/v1/systemone`.
*   **Then**: `src/kev_gate.py` raises `KevServiceError` with diagnostic context instead of silently falling back to [src/gate.py](../../src/gate.py) on Keera.

--------------------------------------------------------------------------------

## Technical Plan (Architecture)

### End-to-End Pipeline Data Flow

```mermaid
flowchart LR
    subgraph Legend["Legend"]
        direction TB
        L1["Existing Component"]
        L2["Planned Component"]
        L3["Downstream Dependency"]
    end

    Q["User query<br/>(DE / EN / FR / IT)"] --> H["Q6 identifier extractor<br/>(src/doc_mapper.py)"]
    Q --> K["Kev gate client<br/>(src/kev_gate.py -> kev.serve)"]
    K -->|"timeout or error"| ERR["Raise KevServiceError"]
    K --> P["Refusal sum >= 0.90<br/>and Q6 override"]
    P -->|"reject or clarify"| R["FilterResult early exit"]
    P -->|"handle"| M["Nested union scope weights<br/>(Group B and C noul)"]
    H --> M
    M --> RAG["Downstream retrieval<br/>(BM25 and soft boost)"]
    H --> RAG

    style Legend fill:#ffffff,stroke:#111827,color:#111827
    style L1 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style L2 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style L3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Q fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style H fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style K fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style ERR fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style P fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style R fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style M fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style RAG fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
```

### Kev-8B Native `choice` and `noul` Card Model (`Apertus-v1.5-8B`)

Built on [jaredpalmer/kev](https://github.com/jaredpalmer/kev) (`@0588f85`) with [apertus.patch](https://github.com/prakash-aryan/parlamentsthemen/blob/aea17bce503eac75d19a5b8b30f3c2e1bbe17ac5/third_party/kev/apertus.patch), the model trains a rank-16 LoRA adapter and `<decide>` / `</opt>` pointer head from scratch on `Apertus-v1.5-8B` via `kev.train`. One `POST /v1/systemone` call prefills the query once into KV cache and evaluates:

*   **Group A — Early-Gate `choice` Card (1 card, 6 options):** `technical`, `commercial`, `wind_calc`, `out_of_portfolio`, `off_topic`, `underspecified`. Triggered when `1.0 - p_technical >= 0.90`, selecting `argmax` among the 5 non-technical options.
*   **Group B — Product and System Scope `noul` Cards (7 cards):** `about_fastener` (`fasteners`), `about_sleeve` (`sleeves`), `about_stress_plate` (`stress_plates`), `about_isoweld` (`isoweld_pullthrough`, `overview`), `about_tools` (`tools`), `about_sika` (`sika`), `needs_system_overview` (`overview`). Steel, wood, and concrete substrate queries (`FS-032`) map to `needs_system_overview` and `about_fastener` (`01 System & Product Overview` and `02 Fasteners`).
*   **Group C — Document Class and Specialty Scope `noul` Cards (8 cards):** `needs_catalogues` (`catalogues`), `needs_operating_instructions` (`operating_instructions`), `needs_warranty` (`warranties`), `needs_compliance_dop_eta` (`dops`: Declarations of Performance; `eta`: European Technical Assessments), `needs_fm_coc_epd` (`fm_coc`: FM Approvals; `epds`: Environmental Product Declarations), `needs_hardboard` (`hardboard`: hardboard pre-drilling recommendations), `needs_safety_factors_ym` (`safety_factors_ym`: partial safety factors $Y_m$), `needs_fr_infos` (`fr_infos`: Flat Roofing technical bulletins).

### Training Data and Calibration Splits

Because [practice_set/SFS_training_set_10.jsonl](../../practice_set/SFS_training_set_10.jsonl) has only 10 seed queries (`0 FR`), training uses synthetic 4-language (`DE / EN / FR / IT`) question-to-label records (target ≥50 positive examples per `noul` card, zero SFS document text) partitioned into four disjoint splits:

1.  **Train split:** Trains the `Apertus-v1.5-8B` LoRA adapter and pointer head via `kev.train`.
2.  **Calibration split:** Fits temperature/Platt scaling (`ECE <= 0.05`).
3.  **Dev tuning split:** Tunes `alpha` and `tau` for soft boosting.
4.  **Locked holdout (`test_5`):** Final 5-query held-out benchmark split, never inspected or used for training or tuning.

### Canonical Deterministic Helpers (`src/doc_mapper.py`)

[src/doc_mapper.py](../../src/doc_mapper.py) remains the canonical module for deterministic `Q6` identifier extraction (`extract_identifiers`), token normalization (`normalize_match_token`), `PER_SKU_DIRS`, and tag-to-directory mappings (`PRODUCT_TAG_PATHS`, `MATERIAL_TAG_PATHS`, `DOC_CLASS_TAG_PATHS`, `resolve_mapped_paths`). `extract_identifiers` is extended to detect system-family names (`isofast`, `isotak`, `isoweld`) alongside SKU codes and board brands.

### Nested Union Routing and Soft-Boost Contract

1.  **`FilterResult` Extension:** Extend `FilterResult` in [src/gate.py](../../src/gate.py) with `scope_weights: dict[str, float] = Field(default_factory=dict)` (mapping directory prefixes or resolved relative file paths to `[0.0, 1.0]` weights; defaults to `{}` for backward compatibility with `src/gate.py`).
2.  **Nested Union Inside `PER_SKU_DIRS`:** For all Group B and C `noul` cards with `p_i >= tau`, `compute_nested_prefix_weights` maps each card to its target paths. Inside `PER_SKU_DIRS` (`02 Fasteners`, `03 Sleeves`, `04 Stress Plates`, `06 Sika`, `DoPs`, `Warranties`, `FR Infos`), weights are emitted only for files matching `identifiers.product_codes` (ignoring `board_brands` so board-plus-fastener queries still boost fasteners); non-matching files in those directories remain unboosted (`1.0`).
3.  **Soft Multiplicative Boost Formula:** Downstream retrieval computes `matched_weight = max((w for key, w in scope_weights.items() if chunk_matches(key)), default=0.0)` and multiplies BM25 scores by `1.0 + alpha * matched_weight`, enforcing a strict `top_k` page cutoff.

### GPU Serving via `kev.serve` (`KEV_ENDPOINT_URL`)

*   **Inference Server:** Run upstream `python -m kev.serve` on the target GPU host (configured via `KEV_ENDPOINT_URL` and `KEV_API_KEY`), loading the trained `Apertus-v1.5-8B` LoRA checkpoint in `KEV_DTYPE=bfloat16`.
*   **Client (`src/kev_gate.py`):** Calls `POST $KEV_ENDPOINT_URL/v1/systemone` using `KEV_GATE_TIMEOUT_SECONDS` (default `5.0s`, 1 transient retry on connection reset). On timeout or HTTP error, it raises `KevServiceError` without falling back to Keera.

### Additional Resources

*   Kev framework, `kev.serve`, `kev.train`, and `TypeSafeClient`: [jaredpalmer/kev](https://github.com/jaredpalmer/kev)
*   Apertus patch and technical report: [parlamentsthemen technical_report.md](https://github.com/prakash-aryan/parlamentsthemen/blob/aea17bce503eac75d19a5b8b30f3c2e1bbe17ac5/technical_report.md) ([apertus.patch](https://github.com/prakash-aryan/parlamentsthemen/blob/aea17bce503eac75d19a5b8b30f3c2e1bbe17ac5/third_party/kev/apertus.patch))

--------------------------------------------------------------------------------

## Alternatives Considered

### Alternative A: Keera Gateway Two-Stage Tool-Call Gate (`src/gate.py`)

*   **Pros**: Zero GPU hosting required; uses `apertus-v1-5-8b` directly on `gateway.keera.ch`.
*   **Cons**: Requires two sequential tool-call round-trips (`Stage 1 -> Stage 2`), cannot load custom LoRA adapters or `noul` prompt cards, and does not emit per-card scope weights.
*   **Reason for Rejection**: Rejected by author: requires a self-hosted 8B Kev model supporting single-request KV-cached `choice` and `noul` card evaluation.

### Alternative B: Custom FastAPI Server (`serve_kev.py`) and 19 Linear BCE Heads

*   **Pros**: Uniform 19-head sigmoid schema.
*   **Cons**: Reinvents `kev.serve` (`/v1/systemone`), `kev.train`, and Kev's native `<decide>` / `</opt>` pointer head, and forces post-hoc precedence tie-breaking on mutually exclusive Group A categories.
*   **Reason for Rejection**: Rejected by author in favor of upstream `kev.serve` with 1 Group A `choice` card and 15 Group B/C `noul` cards.

### Alternative C: Hard Directory Union Masking and Silent Keera Failover

*   **Pros**: Strictly narrows `allowed_prefixes` before BM25 and masks GPU downtime with Keera fallback.
*   **Cons**: Hard-masking over `FR Infos` (322) and `Warranties` (227) without a SKU expands or drops recall if a card misfires; silent failover hides availability bugs and mixes two different gate behaviors.
*   **Reason for Rejection**: Rejected by author: use nested soft multiplicative boosting (`1.0` fallback when uncertain) and explicit gate selection with no hidden fallbacks.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security and Privacy:** Require HTTPS/TLS for any non-localhost `KEV_ENDPOINT_URL` and require a non-empty `KEV_API_KEY` bearer token. Cap input query length (e.g., 4,096 chars) before calling `kev.serve` to prevent `422` token-limit errors, map `401`/`422`/`5xx` responses to `KevServiceError`, and reuse `_hash_query` from [src/gate.py](../../src/gate.py) for privacy-safe structured logging.
*   **Performance and Hardware:** `Apertus-v1.5-8B` + rank-16 LoRA in `bfloat16` requires a >=24 GB VRAM GPU host; validate `bf16` vs `fp32` probability drift during calibration. Configure `KEV_GATE_TIMEOUT_SECONDS=5.0` with at most 1 transient retry.

--------------------------------------------------------------------------------

### Future Improvements

*   **Option-Order Permutation Check:** Validate Group A `choice` option-order stability using `kev.serve`'s `POST /v1/systemone/permute` endpoint.
*   **Retrieval Soft-Boost Integration:** Wire `FilterResult.scope_weights` into `src/rag.py` once `feat/retrieval-baseline` merges.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Target Files to Create/Modify

#### 1. `src/gate.py` (Modify)

*   **Type / Scope**: Python gate schema module.
*   **Proposed Changes**: Add `scope_weights: dict[str, float] = Field(default_factory=dict)` to `FilterResult`, keeping default `{}` so existing Keera-gateway callers remain unchanged.
*   **Rationale**: Provides one shared `FilterResult` contract across both `src/gate.py` and `src/kev_gate.py`.

#### 2. `src/doc_mapper.py` (Modify)

*   **Type / Scope**: Python taxonomy, `Q6` extraction, and path-mapping module.
*   **Proposed Changes**:
    *   Add `system_families: list[str] = Field(default_factory=list)` to `Identifiers` (separate from `product_codes` and `board_brands`) and extend `extract_identifiers` to match `isofast`, `isotak`, and `isoweld` (stored lowercase, excluded from `PER_SKU_DIRS` filename filtering).
    *   Add `NOUL_CARD_TO_PATHS: dict[str, tuple[str, ...]]` mapping the 15 Group B and C `noul` cards directly to their canonical folder tuples (reusing `PRODUCT_TAG_PATHS`, `MATERIAL_TAG_PATHS`, and `DOC_CLASS_TAG_PATHS` constants without `ProductTag`/`DocClassTag` key ambiguity).
    *   Export `DEFAULT_KEV_TAU = 0.5` and `compute_nested_prefix_weights(card_probs: dict[str, float], identifiers: Identifiers, tau: float = DEFAULT_KEV_TAU, check_disk: bool = True) -> dict[str, float]`:
        *   Aggregates overlapping card mappings by `max(p_i)`.
        *   Inside `PER_SKU_DIRS`, filters filenames strictly by `identifiers.product_codes` (ignoring `board_brands` and `system_families`); when `identifiers.product_codes` is empty, emits the directory prefix itself with weight `max(p_i)`.
*   **Rationale**: Reuses existing path constants, prevents `board_brands` tokens from zeroing out fastener/sleeve boosts, and keeps unit tests disk-independent via `check_disk=False`.

#### 3. `src/kev_gate.py` (Create)

*   **Type / Scope**: Python pre-retrieval gate client and orchestrator.
*   **Proposed Changes**:
    *   Define `MAX_QUERY_CHARS = 4096`, `DEFAULT_KEV_MODEL = "kev-latest"`, `DEFAULT_KEV_TIMEOUT_SECONDS = 5.0`, and `KevServiceError(RuntimeError)`.
    *   Define `KEV_CARDS` using Kev's `SystemOne` card schema (`id`, `kind`, `instructions`, `criteria`, `options`): 1 Group A `choice` card (`id="gate_category"`, 6 options: `technical`, `commercial`, `wind_calc`, `out_of_portfolio`, `off_topic`, `underspecified`) and 15 Group B/C `noul` cards.
    *   Implement `score_query_kev(query: str, *, endpoint_url: str | None = None, api_key: str | None = None, model: str | None = None, timeout: float | None = None, client: httpx.Client | None = None) -> tuple[dict[str, float], dict[str, float], float]` returning `(group_a_probs, noul_probs, latency_ms)`:
        *   Validates `len(query) <= MAX_QUERY_CHARS` (raising `ValueError` on overflow), enforces HTTPS for non-localhost `endpoint_url` and non-empty `api_key` (raising `ConfigurationError` from `src/gate.py`), and calls `POST {endpoint_url}/v1/systemone` with bearer auth and at most 1 retry on transport/timeout/`5xx` errors (never retrying `401`/`422`; raising `KevServiceError` on failure with zero fallback to Keera).
    *   Implement `classify_query_kev(query: str, *, query_id: str | None = None, endpoint_url: str | None = None, api_key: str | None = None, model: str | None = None, timeout: float | None = None, tau: float | None = None, check_disk: bool = True, client: httpx.Client | None = None) -> FilterResult`:
        *   Calls `score_query_kev` and `extract_identifiers(query)`.
        *   Applies `1.0 - p_technical >= 0.90`: maps `"underspecified"` to `decision="clarify"` (`reason_category="underspecified"`) unless `identifiers` has any `product_codes`, `system_families`, or `board_brands` (which overrides to `decision="handle"`, `reason_category="in_domain"`). Maps the other 4 non-technical categories to `decision="reject"` (never overridden by `Q6`).
        *   On `handle`, populates `FilterResult` (`tags=None`, `mapped_paths`, `resolved_files`, `scope_weights=compute_nested_prefix_weights(...)`, `fallback_triggered=False`, `latency_ms`) and logs via `_log_result` / `_hash_query` from `src/gate.py`.
*   **Rationale**: Aligns with `src/gate.py` (`FilterResult`, `ConfigurationError`, `_log_result`), exposes raw probabilities via `score_query_kev` for ECE evaluation, and delegates GPU serving to `kev.serve`.

#### 4. `scripts/eval_gate.py` (Modify)

*   **Type / Scope**: Gate evaluation and benchmarking script.
*   **Proposed Changes**: Add `--gate kev` mode, `--data` CLI flag (pointing to the disjoint eval JSONL with per-card labels, `test_5` excluded), and a separate `"kev"` cache namespace in `.cache/eval_gate_cache.json`. Call `score_query_kev` and `classify_query_kev` to report false-refusal count, out-of-scope recall, per-card ECE, and p50/p95 latency.
*   **Rationale**: Quantifies Kev (`Apertus-v1.5-8B`) performance and calibration against the baseline gate without colliding with cached `v2` results.

#### 5. `tests/unit_tests/test_kev_gate.py` (Create)

*   **Type / Scope**: Unit test suite (mocked `httpx.MockTransport`, no GPU required).
*   **Proposed Changes**:
    *   Test `KEV_CARDS` payload construction and `score_query_kev` HTTP status handling (`401`, `422`, `5xx` retry once, timeout).
    *   Test Group A `1.0 - p_technical >= 0.90` split-refusal handling and `Q6` `underspecified` override (including `isofast`/`isotak`/`isoweld`, and verifying `reject` categories are never overridden).
    *   Test `compute_nested_prefix_weights` (`product_codes` vs `board_brands` vs empty `product_codes` inside `PER_SKU_DIRS`, `max` aggregation, and `{}` fallback when `< tau`).
    *   Test `MAX_QUERY_CHARS` guard, TLS/`KEV_API_KEY` `ConfigurationError`, and explicit `KevServiceError` on unreachable/timed-out Kev endpoint (asserting zero calls to `src.gate.classify_query`).
*   **Rationale**: Verifies gate contract, nested routing weights, security guards, and no-hidden-fallback behavior in CI.

#### 6. `.env.example` and `pyproject.toml` (Modify)

*   **Type / Scope**: Configuration and dependency manifest.
*   **Proposed Changes**: Document `KEV_ENDPOINT_URL`, `KEV_API_KEY`, `KEV_MODEL`, `KEV_GATE_TAU`, and `KEV_GATE_TIMEOUT_SECONDS` in `.env.example`; add `httpx` to `dependencies` in `pyproject.toml`.
*   **Rationale**: Configures `kev.serve` connectivity without adding local PyTorch or GPU dependencies.

### Verification Plan

*   **Unit Tests**: `uv run pytest tests/unit_tests/test_kev_gate.py tests/test_gate.py` (mocked HTTP transport; all tests must pass).
*   **Static Analysis and Linting**: `uv run ruff check src/ tests/ scripts/` and `uv run mypy src/kev_gate.py src/doc_mapper.py src/gate.py`.
*   **Calibration and Gate Eval**: `uv run python scripts/eval_gate.py --gate kev --data <eval_split.jsonl>` (`test_5` excluded), targeting `0` false refusals and `ECE <= 0.05`.
*   **E2E Smoke Test (`kev.serve`)**: `curl -H "Authorization: Bearer $KEV_API_KEY" $KEV_ENDPOINT_URL/v1/models` followed by `POST $KEV_ENDPOINT_URL/v1/systemone` on sample `DE / EN / FR / IT` queries.

--------------------------------------------------------------------------------

<!-- Provenance: Indicates initial structural drafting via EGM (Elephant-Goldfish Model). -->

*Drafted with EGM*
