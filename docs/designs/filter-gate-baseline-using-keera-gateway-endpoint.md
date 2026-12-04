# Filter Gate: baseline using Keera gateway endpoint

*   **Author:** Jan Karaś
*   **Status:** Draft
*   **Date:** 2026-12-04

--------------------------------------------------------------------------------

## Overview

The Pre-Retrieval Filter Gate is a binary intake classifier (`handle` vs. `reject`) that sits in front of the SFS flat-roof RAG pipeline. Given a raw user query from an internal SFS construction engineer, it decides whether the query belongs to the SFS technical documentation domain or should be rejected before retrieval and generation run.

## The Problem

Internal SFS construction engineers submit queries in multiple languages (including German, English, and Italian) to the flat-roof assistant. Without an upfront filter, out-of-scope queries—such as random off-topic chatter, commercial/ERP requests (pricing, quotes, stock, purchasing advice), and questions about third-party products or legal/warranty matters—trigger unnecessary retrieval and risk generating hallucinated numbers, prices, or third-party product recommendations.

At the same time, the gate must not block valid technical queries, underspecified technical queries that need a clarifying question (such as `FS-036`), or queries about valid SFS products on unsupported substrates that require datasheet-grounded refusal and alternatives (such as `FS-032`). The gate operates without retrieval or deep domain verification, using `apertus-v1-5-8b` (the smallest model available on the Keera gateway at `https://gateway.keera.ch/api/v1`) as the initial inference backend.

## Goals

*   **Protect In-Domain Recall:** Avoid false rejections on valid SFS flat-roof technical queries, including queries about installation, tooling, system differences, underspecified compatibility questions (`FS-036`), and invalid product-substrate pairings (`FS-032`) that downstream RAG must resolve.
*   **Reject Clear Out-of-Scope Queries Early:** Block off-topic chatter, commercial/transactional/ERP queries (prices, price lists, quotes, stock, lead times, orders, purchasing recommendations), and out-of-portfolio topics (third-party materials, competitor equivalents, legal/warranty) before retrieval.
*   **Multilingual Coverage:** Handle queries in DE, EN, and IT consistently using the Apertus v1.5 API.
*   **Measurable Baseline:** Evaluate binary gate precision and false-rejection rate against [practice_set/SFS_training_set_10.jsonl](../../practice_set/SFS_training_set_10.jsonl) and synthetic boundary cases.

## Non-Goals

*   **No Retrieval or Datasheet Verification:** This component does not query the vector store, parse product sheets, or check substrate compatibility (`FS-032` belongs downstream).
*   **No Clarifying-Question Generation:** This component outputs a binary `handle` / `reject` decision; generating follow-up questions (`FS-036`) belongs downstream.
*   **No Local Model Hosting or Fine-Tuning in V1:** V1 uses the Keera gateway API (`KEERA_GATEWAT_TOKEN`); local `kev` + `apertus.patch` or `Cloudflare/clef` migration is deferred.
*   **No ERP or Pricing Integration:** The gate does not look up prices, stock, or material numbers from SAP or the web shop.

## Open Questions

*   **Confidence / Tie-Break Policy:** When the model is uncertain between `handle` and `reject`, should it always default to `handle` to protect in-domain recall?
*   **Refusal Payload:** When the gate outputs `reject`, should the caller return a single static refusal message or a brief reason/redirect (for example, pointing pricing queries to SAP/web shop)?

## Critical User Journeys (CUJs)

### CUJ 1: Valid Technical Query (Pass Through)

*   **Given**: An SFS construction engineer submits a technical question about SFS flat-roof fasteners, sleeves, plates, or tools (for example, `FS-003`, `FS-004`, `FS-006`, `FS-009`, or `FS-036`).
*   **When**: The Filter Gate evaluates the raw query text via the Apertus v1.5 API.
*   **Then**: The gate returns `handle` and forwards the query to the downstream RAG / clarification pipeline.

### CUJ 2: Invalid Product-Substrate Query (Pass Through to Grounded RAG)

*   **Given**: An SFS construction engineer asks for performance values of an SFS product on an unsupported substrate (for example, `FS-032`: pull-out value of `BS-6,1` on concrete).
*   **When**: The Filter Gate evaluates the query without checking datasheets.
*   **Then**: Because the query asks about an SFS fastener in the flat-roof domain, the gate returns `handle` so downstream RAG can refuse the unsupported value and list documented concrete fasteners.

### CUJ 3: Commercial, Out-of-Portfolio, or Off-Topic Query (Early Reject)

*   **Given**: An SFS construction engineer asks for pricing, stock, purchasing advice (*"buy X for Y euro"*), third-party insulation boards (`FS-030`), competitor equivalents, legal/warranty advice, or unrelated chatter.
*   **When**: The Filter Gate evaluates the query.
*   **Then**: The gate returns `reject` before retrieval runs, preventing RAG execution and hallucinated commercial or third-party answers.

## Technical Plan (Architecture)

### Component Overview

The Filter Gate is a single stateless Python module (`src/gate.py`) that wraps an OpenAI-compatible chat-completions call to the Keera gateway (`https://gateway.keera.ch/api/v1`) using `apertus-v1-5-8b` and `KEERA_GATEWAT_TOKEN` loaded from `.env`.

```text
User Query (DE/EN/IT)
        │
        ▼
┌─────────────────────────────────────────┐
│ Pre-Retrieval Filter Gate               │
│ (apertus-v1-5-8b @ gateway.keera.ch)    │
│  - temperature = 0                      │
│  - tool/schema output: handle | reject  │
└───────┬─────────────────────────┬───────┘
        │                         │
   decision == "handle"      decision == "reject"
   (or API/parse fallback)        │
        │                         ▼
        ▼                  Return early refusal
  Downstream RAG           (skip retrieval & generation)
  & Grounded Answerer
```

### Decision Schema & Prompt Contract

`apertus-v1-5-8b` supports tool calling, so the gate enforces a structured tool-call response rather than free-form text parsing:

*   **Public output:** Binary `decision` (`"handle"` or `"reject"`).
*   **Internal telemetry field:** Optional `reason_category` (`"in_domain"`, `"off_topic"`, `"commercial"`, `"out_of_portfolio"`) logged for debugging and threshold tuning without changing the binary return contract.

The system prompt defines the boundary around **information-source type** rather than memorized training examples:

*   **Route to `handle`:** Any technical question about SFS flat-roof fastening systems, fasteners, sleeves, stress plates, installation tools, pre-drilling, RPM, pull-out/load specs, packaging, material numbers, system comparisons, or underspecified fastening questions (`FS-036`), including queries pairing an SFS product with an unverified substrate (`FS-032`).
*   **Route to `reject`:** Only queries that are clearly:
    1.  **Off-topic / random chatter** unrelated to flat-roof fastening.
    2.  **Commercial / transactional / ERP queries** (prices, price lists, quotes, stock, lead times, orders, or purchasing recommendations such as *"buy X for Y euro"*).
    3.  **Out-of-portfolio topics** (third-party materials such as insulation boards or membranes, competitor equivalents, legal or warranty questions).

### Fail-Open Fallback Policy

To enforce the primary invariant (avoiding false rejections of valid SFS queries):

*   If the Keera gateway times out, returns an HTTP error, or fails to emit a valid tool call, the gate logs the error and defaults to **`handle`**, letting downstream RAG process the query.
*   If the prompt encounters an ambiguous boundary case (for example, a technical term without clear commercial or third-party markers), the prompt instructs the model to choose **`handle`**.

## Alternatives Considered

### Alternative A: Zero-Shot `Cloudflare/clef` (`clef-flash` 9B / `clef` 27B)

*   **Pros**: Single-pass decision model with calibrated option probabilities and no autoregressive text generation.
*   **Cons**: Introduces a separate model/hosting dependency outside the CSCS Keera gateway.
*   **Reason for Rejection**: Deferred by author for V1: the team chose the Keera gateway (`apertus-v1-5-8b`) for baseline simplicity and unified API access. Earmarked to benchmark after baseline Filter Gate results are collected.

### Alternative B: Fine-Tuned `jaredpalmer/kev` with `apertus.patch` (Apertus 1.5 8B)

*   **Pros**: Single-pass LoRA + pointer-head classification on top of Apertus 1.5 8B with calibrated confidence scores.
*   **Cons**: Requires generating and filtering a larger silver-label dataset (hundreds of examples), GPU training/hosting infrastructure (not practical locally on an Intel Mac), and ongoing model maintenance.
*   **Reason for Rejection**: Deferred by author for V1: building a fine-tuned decision model before establishing an API baseline adds unnecessary setup and training overhead. Earmarked to test after baseline Filter Gate results are collected.

### Alternative C: Larger or Thinking-Mode Keera Models (`apertus-v1-5-70b`, `*-thinking`)

*   **Pros**: Potentially stronger zero-shot reasoning on borderline queries.
*   **Cons**: Higher latency and inference cost; `-thinking` variants do not support tool calls, requiring fragile text parsing.
*   **Reason for Rejection**: Rejected by author: instructed to use the smallest available model (`apertus-v1-5-8b`), which also supports tool calls.

### Alternative D: Keyword Rules & Narrow Training-Derived Filters

*   **Pros**: Zero API latency and deterministic execution.
*   **Cons**: Overfits to the 10-item training set and breaks across DE/EN/IT phrasing—for example, blocking `"empfiehlt"` (*recommends*) in `FS-009` while trying to block commercial product recommendations.
*   **Reason for Rejection**: Rejected by author: too brittle and prone to false rejections on valid SFS technical queries.

## Non-Functional Requirements

*   **Security & Secrets:** `KEERA_GATEWAT_TOKEN` is read from environment variables / `.env` (already gitignored) and never logged or committed.
*   **Performance & Latency:** Using `apertus-v1-5-8b` with `temperature=0`, a compact system prompt, and a single tool-call output minimizes token generation overhead per request.
*   **Observability:** Every gate call logs `(query_hash_or_id, decision, reason_category, latency_ms, fallback_triggered)` so false rejections or latency spikes can be audited.

### Future Improvements

*   **Benchmark `Cloudflare/clef`:** Evaluate zero-shot `clef-flash` (9B) or `clef` (27B) against the `apertus-v1-5-8b` baseline once baseline metrics are collected.
*   **Fine-tune `kev` + `apertus.patch`:** If the baseline gate needs lower latency or higher precision on borderline cases, generate consensus-filtered silver labels and fine-tune a `kev` + Apertus 1.5 8B decision model.

## Detailed Implementation Plan

### Target Files to Create/Modify

#### 1. `pyproject.toml` (Create)

*   **Type / Scope**: `uv` Project & Dependency Manifest
*   **Proposed Changes**: Initialize the project with `uv` and declare minimal runtime and test dependencies (`openai`, `pydantic`, `python-dotenv`, `pytest`) needed to call the OpenAI-compatible Keera gateway, validate structured tool outputs, load `KEERA_GATEWAT_TOKEN` from `.env`, and run unit tests.

#### 2. `src/gate.py` (Create)

*   **Type / Scope**: Core Filter Gate Module (flat layout in `src/`)
*   **Proposed Changes**:
    *   Load `KEERA_GATEWAT_TOKEN` from environment variables (`.env` via `python-dotenv`), raising a clear configuration error if the token is missing.
    *   Initialize an OpenAI-compatible client pointed at `https://gateway.keera.ch/api/v1` targeting model `apertus-v1-5-8b`.
    *   Define the output schema `FilterResult(decision: "handle" | "reject", reason_category: "in_domain" | "off_topic" | "commercial" | "out_of_portfolio", fallback_triggered: bool, latency_ms: float)`.
    *   Define the system prompt encoding the domain-boundary rules (passing SFS flat-roof technical queries, underspecified fastening queries, and substrate-mismatch queries as `handle`; rejecting only off-topic chatter, commercial/ERP/purchasing advice, and out-of-portfolio topics).
    *   Expose `classify_query(query: str) -> FilterResult` with `temperature=0`, a bounded request timeout, forced tool-call extraction, structured logging, and a fail-open fallback returning `decision="handle"` (`fallback_triggered=True`) on any API or parsing failure.

#### 3. `tests/test_gate.py` (Create)

*   **Type / Scope**: Unit Tests (Mocked API)
*   **Proposed Changes**: Add deterministic unit tests importing `src/gate.py` and mocking the Keera client to verify:
    *   Valid `handle` and `reject` tool-call responses map to the expected `FilterResult`.
    *   API timeouts, HTTP errors, and malformed tool arguments trigger the fail-open fallback (`decision="handle"`, `fallback_triggered=True`).
    *   Missing `KEERA_GATEWAT_TOKEN` fails fast with an explicit error.

#### 4. `scripts/eval_gate.py` (Create)

*   **Type / Scope**: Baseline Evaluation Script
*   **Proposed Changes**: Read [practice_set/SFS_training_set_10.jsonl](../../practice_set/SFS_training_set_10.jsonl), run `classify_query` from `src/gate.py` on each `Question`, and report per-item `decision`, `reason_category`, `latency_ms`, the false-rejection rate on `Answer` and `Clarifying question` items (target: 0%), and the early-rejection rate on commercial/out-of-portfolio items.

### Verification Plan

*   **Unit Tests**: `uv run pytest tests/test_gate.py` (all mocked tests pass with zero network calls).
*   **Baseline Evaluation**: `uv run python scripts/eval_gate.py` against [practice_set/SFS_training_set_10.jsonl](../../practice_set/SFS_training_set_10.jsonl) using live `KEERA_GATEWAT_TOKEN`, verifying 0% false rejections on `Answer` and `Clarifying question` rows (`FS-003`, `FS-004`, `FS-006`, `FS-009`, `FS-036`) and `handle` pass-through on `FS-032`.

## Evaluation Results

*   **Evaluation Script:** [scripts/eval_gate.py](../../scripts/eval_gate.py)
*   **Dataset:** [practice_set/SFS_training_set_10.jsonl](../../practice_set/SFS_training_set_10.jsonl)
*   **Cached Results JSON:** [.cache/eval_gate_cache.json](../../.cache/eval_gate_cache.json)

Baseline run summary (mapping `handle` and `Clarifying question` to `"Answer"`, and all other values to `"No answer"`):

*   **Accuracy:** `9/10` (`90.0%`)
*   **Must-handle items (`Answer` + `Clarifying`):** `5` — **False rejections:** `0/5` (`0.0%`)
*   **Early-reject candidates:** `5` — **Early rejections:** `4/5` (`80.0%`; `FS-032` intentionally passes through as `handle` for downstream RAG)
*   **Fallbacks triggered:** `0/10`

--------------------------------------------------------------------------------

<!-- Provenance: Indicates initial structural drafting via EGM. -->

*Drafted with EGM*
