# Stage 6: Comprehension Test (`docs/designs/kev-binary-filter-gate.md`)

**What this proposes**
The document proposes adding a self-hosted pre-retrieval filter gate (`src/kev_gate.py`) for the SFS flat-roof RAG pipeline over 819 multilingual (`DE / EN / FR / IT`) documents. It runs `Apertus-v1.5-8B` (with an `apertus.patch`) behind `kev.serve` (`POST /v1/systemone`) to prefill each user query once into KV cache and evaluate 15 prompt cards in a single request: 1 mutually exclusive 6-way `choice` card (Group A for early-gate routing, refusal, or clarification at `p >= 0.90`) and 14 binary `noul` cards (Groups B & C for product families and document classes). It reuses deterministic `Q6` identifier extraction and path mappings in `src/doc_mapper.py` to override `underspecified` predictions when a product code or board brand is detected, and to compute nested soft multiplicative score boosts (`1.0 + alpha * matched_weight`) for downstream retrieval—restricting boosts inside large per-SKU directories (`PER_SKU_DIRS`) to files matching extracted `Q6` tokens and falling back to `1.0` (full-corpus search) when all scope cards are below `tau`. When configured to use Kev, `src/kev_gate.py` explicitly raises `KevServiceError` if `KEV_ENDPOINT_URL` is unreachable or times out rather than falling back to the existing `src/gate.py` gate.

**How the existing system works, per this document**
The existing system is an SFS flat-roof RAG pipeline indexing 819 documents in `DE / EN / FR / IT` under `resources/raw/SFS_HackApertus_Basel_2026/`. It currently routes queries through a Keera-gateway filter (`src/gate.py`) calling `apertus-v1-5-8b` on `gateway.keera.ch`, which in V2 requires two sequential tool-call round-trips (`Stage 1 -> Stage 2`), returns a `FilterResult` contract, and cannot serve custom LoRA adapters or Kev prompt cards. `src/doc_mapper.py` already provides deterministic `Q6` identifier extraction (`extract_identifiers`), token normalization (`normalize_match_token`), and tag-to-directory mappings (`PRODUCT_TAG_PATHS`, `MATERIAL_TAG_PATHS`, `DOC_CLASS_TAG_PATHS`, `resolve_mapped_paths`). Downstream retrieval uses BM25 with `top_k` page cutoffs, and `scripts/eval_gate.py` benchmarks gate behavior against an evaluation dataset that excludes a held-out `test_5` split.

---

### Findings (Comprehension Gaps, Undefined Terms & Missing Context)

1. **Severity:** Major
   **Affected Scope:** `FilterResult` & `compute_nested_prefix_weights` handoff (Lines 18, 67, 110, 153, 161)
   **Discrepancy Description & Rationale:** The document states that `src/doc_mapper.py` will export `compute_nested_prefix_weights(card_probs, identifiers, tau)` to compute per-path/per-file boost weights (Line 153) and that downstream retrieval will multiply chunk scores by `1.0 + alpha * matched_weight` (Line 110). However, `src/kev_gate.py` (Line 161) only lists `FilterResult` fields `tags`, `mapped_paths`, `resolved_files`, and `latency_ms` (plus `decision` on Line 67). It never states how `compute_nested_prefix_weights` is attached to `FilterResult` or passed to retrieval, nor does the Detailed Implementation Plan list any retrieval file to consume it (noting only in Line 46 that `feat/retrieval-baseline` is not yet merged).

2. **Severity:** Major
   **Affected Scope:** `matched_weight` aggregation formula (Lines 110, 153)
   **Discrepancy Description & Rationale:** Line 110 specifies the retrieval boost formula `1.0 + alpha * matched_weight`, and Line 153 mentions `compute_nested_prefix_weights(card_probs, identifiers, tau)`. The document never defines how `matched_weight` is calculated when one or multiple Group B+C `noul` cards score `>= tau` (e.g., `max(p_i)`, `sum(p_i)`, weighted average, or binary `1.0`), leaving the actual scoring behavior ambiguous.

3. **Severity:** Major
   **Affected Scope:** `Q6` (Lines 18, 26, 32, 39, 54, 60, 83, 86, 104, 108, 109, 152, 173)
   **Discrepancy Description & Rationale:** `Q6` is referenced 13 times across the document (`Q6` SKU/board extraction, `Q6` filename matching, `Q6` override, `Q6` tokens), but is never defined. A naive reader cannot tell what `Q6` stands for or why deterministic identifier extraction is labeled `Q6`.

4. **Severity:** Major
   **Affected Scope:** `FS-036` (Line 65)
   **Discrepancy Description & Rationale:** CUJ 3 states: *"An engineer asks for pricing, wind-load calculations, or uses generic nouns without any product code (`FS-036`)."* `FS-036` is never defined. Placed in parentheses immediately after *"without any product code"*, it reads ambiguously as either an example product code (contradicting *"without any product code"*) or an unlinked ticket/failure-mode ID.

5. **Severity:** Major
   **Affected Scope:** LoRA fine-tuning workflow via `kev.train` (Lines 31, 40, 42, 47, 114, 167)
   **Discrepancy Description & Rationale:** Goals, Open Questions, and `scripts/eval_gate.py` all reference running `kev.train` LoRA fine-tuning on `Apertus-v1.5-8B` using question-to-label pairs, yet the Technical Plan and Detailed Implementation Plan contain no description of where the training dataset comes from, how question-to-label pairs are formatted for `choice`/`noul` cards, or how trained LoRA adapters are configured/loaded by `kev.serve`.

6. **Severity:** Major
   **Affected Scope:** `test_5` (Lines 31, 167, 186)
   **Discrepancy Description & Rationale:** `test_5` is referenced three times as a split that must remain *"strictly untouched"* / *"excluded"*, without explaining what `test_5` is (e.g., a 5-query final holdout, a 5% split, or a specific named benchmark file) or where it lives.

7. **Severity:** Minor / Nit
   **Affected Scope:** `PER_SKU_DIRS` (Lines 109, 153, 173)
   **Discrepancy Description & Rationale:** `PER_SKU_DIRS` is referenced in §3 (Line 109) and in the Detailed Implementation Plan (Lines 153, 173) as a specific constant, but Line 104 does not list it among existing `src/doc_mapper.py` symbols and Line 153 does not explicitly state whether `PER_SKU_DIRS` already exists or is being added in `src/doc_mapper.py`.

8. **Severity:** Minor / Nit
   **Affected Scope:** Undefined project/domain acronyms & external system names: `SFS`, `Keera` (`gateway.keera.ch`), `DoPs`/`ETA`, `fm_coc`/`epds`, `hardboard_ym`/`safety_factors_ym`, `FR Infos`, `feat/retrieval-baseline`, `V1/baseline` vs `V2`, `EGM` (Lines 11, 22, 24, 25, 46, 100, 109, 129, 191–193)
   **Discrepancy Description & Rationale:**
   - **SFS** (Line 11) and **Keera / `gateway.keera.ch`** (Lines 22, 41) are used without a brief inline definition or link for a new team member.
   - **Domain document/tag acronyms** (`DoPs`, `eta`, `fm_coc`, `epds`, `hardboard_ym` / `safety_factors_ym`, `FR Infos`) in Lines 25, 100, 109 are never expanded.
   - **`feat/retrieval-baseline`** (Line 46) is referenced as a pending merge dependency without a link or summary of its interface.
   - **`V1/baseline` vs. `V2`** of `src/gate.py` (Lines 24, 129) are referenced without explaining what differentiates them beyond V2's 2 sequential tool calls.
   - **`EGM`** (Lines 191, 193) is an undefined acronym in the provenance footer.
   - **`noul` / `<decide>` / `</opt>`** (Lines 16, 96) are linked to `jaredpalmer/kev` (good), though `noul` is only glossed as `yes/no (noul)` without explaining its origin or how `<decide>` / `</opt>` pointer heads work for a reader who hasn't opened the repo.
