# Build plan: SFS flat-roof assistant on Apertus v1.5

This is the team-facing version. It holds architecture and decisions only, with no SFS document content. Diagrams: [baseline pipeline](https://claude.ai/artifact/5cy5ggeLNZkD55cgfreyjS) · [experiments & alternatives](https://claude.ai/artifact/BiK2n4SwVJzpNXoMT4svDT) (private links; ask Amine for access).

## Goal
- **Batch mode:** about 10 hidden questions in, one file out with answer, sources, and real `started_at` / `finished_at` / `duration_s` per question.
- **Chat mode:** a local UI.
- **Rules:** zero false positives, grounded refusals, clarifying questions when needed, and every claim cited (document + page).
- **Apertus does the core work.** Open-weights helpers are used only for embeddings and reranking.

## Architecture (see the baseline diagram)
**Offline**
- documents → catalog with doc rules (family, role, date, version, superseded_by, exclusions)
- validated **SQLite fact tables**: product ranges, application, combinations, compatibility matrix, catalogue articles and selection tables, hardboard pre-drilling, membrane pull-through, supersession, DoP, warranty
- page store with contextual headers
- indexes: exact code index, FTS5/BM25, bge-m3 dense

**Online**
1. Normalise: language, product-code normaliser, slots.
2. Gates, run in parallel:
   - G1 rules
   - G2 SQL premise check
   - G3 Apertus-8B: Jan's tool-call gate plus a Kev-style logprob gate
   - G4 slot rules
3. One of three paths:
   - (a) a deterministic template from SQL rows
   - (b) RAG: entity-first + BM25 + dense → RRF → reranker → newest-wins → Apertus-70B structured claims
   - (c) a grounded refusal, pointer, or clarifying question
4. Verify each claim:
   - the quote matches the cited page
   - number/code whitelist
   - Apertus-8B yes/no support checks, run in parallel
   - Apertus-70B check, which can only downgrade
5. Render in the expert format, re-check numbers after rendering, then add `KI Konfidenz`.

## Code layout
- `src/gate.py`: Jan's filter gate (team baseline, PR #3).
- `src/sfs_assistant/`:
  - `config.py`, `llm.py`
  - `core/` (types, codes, lang, slots), `ingest/`, `retrieval/`, `gates/`, `paths/`, `verify/`, `render.py`, `i18n.py`
  - `pipeline.py` (`answer()`), `batch.py`, `eval/`, `server.py` + `web/`
- All derived data stays outside the repo in `../data/derived/`. This is required by the SFS terms.

## Priorities
- **Tier 0, never cut:**
  - the batch runner with real timestamps
  - grounded refusal templates and the template path
  - the material-number validator
  - the number whitelist and the post-render check
  - the outage fallback
  - the eval scorer
- **Tier 1:**
  - hybrid retrieval and the reranker
  - both LLM gates
  - the verification stack
  - the supersession table
  - the chat UI
- **Tier 2, only after FP = 0 and p50 < 5 s:**
  - a thinking pass, self-consistency, the 8B/70B agreement check
  - a hallucination probe and a LoRA gate
  - the agentic tool-calling path
  - hand-checked approval values

## Safety rules
1. A product is called "nonexistent" only if its family table is fully validated **and** its code appears on no page. Otherwise the answer is "not found".
2. Numbers are re-checked after rendering.
3. `practice_set/SFS_test_set_5` is used only for milestone runs, never for design, tests or prompts.
4. No SFS-derived content in the repo or in shared pages.
5. LoRA research uses only question → label pairs. Adapters stay local.
6. No response cache in the scored batch run.

## Evaluation (following Jan's structure)
Datasets → gate eval (F1, abstention rate) → retrieval eval (recall@K, doc+page hit) → generation eval (must-have / must-not, citation faithfulness) → end-to-end (quality, multilingual, latency buckets).

Weighted score: FP −3 / +1 / −0.5. Datasets:
- training 10 + extra 10 (primary)
- SQL-perturbation traps and an Opus-generated synthetic set (local only)
- test 5 at milestones only

## Schedule
- Fri: walking skeleton → first numbers → parallel hardening → checkpoint C2 around midnight → overnight experiment loop.
- Sat 08–10: milestone test run and freeze.
- Sat 10–14:30: Nick's Discord answers, then deck, report and video.
