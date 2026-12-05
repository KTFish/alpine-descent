# Session log, 5 Dec 2026 (morning to 12:45): cross-pipeline review, benchmarks, final pipeline

A written record of the working session between Amine and Claude Code, in place of the raw transcript. The raw
transcript is not in git: it contains SFS document text (answers, quoted values, benchmark labels) and a gateway key
printed by an earlier command. Numbers: [cross-pipeline-results.md](cross-pipeline-results.md) and
[benchmarks/](benchmarks/README.md). Diagram: [final-pipeline-diagram.pdf](final-pipeline-diagram.pdf).

## What was asked, in order

1. Review the teammates' branches (Ghassen, Jakob, Jan): their pipelines and benchmarks.
2. Push our code; make the chat's engine dropdown choose the pipeline; copy every teammate pipeline and benchmark to
   this PC and run all benchmarks on all pipelines; then a plan for one consolidated final pipeline.
3. Check Ghassen's claim that his ingestion and retrieval are complete and good.
4. Check Jakob's newly pushed Clef runtime.
5. Deliver all results in one markdown file, with a section on the approaches to ingestion, routing, retrieval and
   generation.
6. Draw every pipeline as a zoomable diagram in the chat page.
7. Implement the recommended final pipeline, benchmark it, make it the default if it is better, draw it.
8. Make every pipeline selectable: ours before the fixes ("Amine"), the final pipeline, and all teammates.
9. The final diagram as a PDF.
10. Walk through Ghassen's full pipeline step by step, judge it, and explain why the final pipeline does not use his
    ingestion, embeddings and retrieval.
11. Push the whole session: conversation, benchmarks, comparison, results file.

## What was done

### Teammate pipelines as engines (items 1, 2, 4)

All teammate code lives in a package called `src`, so each pipeline runs **untouched from its own git worktree** as a
small local HTTP service (`src/sfs_assistant/engines/services/*_service.py`). `engines/remote.py` maps its reply onto
our `Result`, so the chat, the batch runner and every benchmark script take `--engine <name>`.

| Engine | Port | Source |
|---|---|---|
| `alpine` (final) | in process | `feat/core-pipeline` |
| `amine` (before the fixes) | 8204 | worktree `../wt-amine` at `84b8826` |
| `ghassen` / `ghassen8b` | 8201 / 8221 | `ghassen/full-pipeline` @ `4a4f087`, index copied from the GPU node |
| `jan2` / `jan_fields` | 8202 / 8212 | `feat/jev-binary-filter-design` @ `57686fe`, on Ghassen's index / Jakob's DB |
| `jakob` / `jakob_std8b` | 8203 / 8213 | `jacob_dev/release/clef-hybrid-runtime` @ `6bfc4ad`, Clef worker on the GPU node |

`scripts/teammate_engines.sh` opens the SSH tunnels (Kev :8009, embed/rerank :8088; host from `SFS_GPU_NODE`) and starts
every service. One shim: on Windows, Jakob's `selectors`-based pipe read to the Clef worker is replaced by a
thread-based read with the same timeout.

### Benchmarks run (item 2)

Every engine on: Jakob's 108-case development benchmark (his labels and scorer, `scripts/bench_jakob.py`), our 231
eval (`eval/run.py`, 70B judge), Jan's 34 product questions (`scripts/bench_products.py`), plus a retrieval-only
comparison on two gold sets (`scripts/xeng_retrieval/`). Offline analyses: wrong-fact counts, split by question
origin, router simulations (`scripts/xeng_analysis/`).

### Findings (items 3, 5)

- Each pipeline is best on the set its author tuned on. Ours is the only one that is safe on Nick-style questions
  (231: +153.0 / 6 FP; every other pipeline 58–95 FP), because the others always retrieve and write and have no
  slot rules that ask back for a missing substrate or build-up thickness.
- Ghassen's claim holds for retrieval: gold page at rank 1 for 63 of 87 cases vs 29 for ours. His ingestion is the
  most complete (Docling + OCR, row chunks, deduplication, newest-wins). Together our two retrievers reach 80 of 87.
- Jakob's benchmark found 3 real false positives in our templates that our 231 never exercised (an undocumented board
  thickness, an undocumented membrane thickness, a `-B` variant answered with the plain row).
- No router between whole pipelines beats ours on the 231.
- Clef stays out: a non-Apertus model would take the answer/abstain decision.

### Diagrams (item 6)

The chat's Pipeline panel has a diagram for every engine, a picker, Ctrl+wheel zoom around the pointer, drag to pan
and full screen. Our diagram exists in English and German; the teammates' in English.

### Final pipeline (item 7)

Implemented, all deterministic:
- `core/codes.py`: a variant letter after the length (`BS-4.8×50-B`) is its own row; a variant that does not exist
  (`BS-6,1×60-B`) is "not listed; this length exists without the variant: BS-6,1×60 …".
- `paths/pullthrough.py`: a named membrane at a thickness not in the table → "not documented: listed only at X mm".
- `paths/hardboard.py`: an undocumented cover-board thickness → "not documented: documented X, Y mm" (was: RAG).
- Ghassen's retriever as an extra RRF list in our RAG search (`FLAGS.ghassen_retriever`, his `/retrieve`), **off**.

Measured as a paired A/B/C run (A = before, B = fixes, C = B + Ghassen's retriever):

| | 108 outcome / core | 108 wrong facts | 108 traps answered | 231 | Products |
|---|---|---:|---:|---|---|
| A | 77 / 54 | 9 | 7/23 | +153.0 / 6 FP | 34/34, 0 FP |
| **B (shipped)** | **79 / 57** | **7** | **5/23** | **+154.5 / 6 FP** (final re-run) | **34/34, 0 FP** |
| C | 80 / 57 | 7 | 5/23 | +147.0 / 9 FP | 34/34, 0 FP |

C was rejected: +4 correct answers but +3 false positives on the 231, one clearly real. B is the default engine in the
chat ("Final pipeline"), and the batch run uses the same code. Not done, on purpose: answering only the asked
substrate for screwdriver speeds (Nick's own expected answer for FS-009 lists both speeds).

### Ghassen's pipeline reviewed (item 10)

Steps, from his plans and code: inventory → duplicate / language / warranty pass → Docling + OCR reading → table
cleanup (pdfplumber vs Docling) → document metadata → newest wins → product codes and aliases → warranty list and
product changes → row-level chunks, BGE-M3 vectors, fact tables. At question time: searches and a speculative rerank
start before the gate (code match, named rows, BM25, BGE-M3 dense, lookups) → core gate (our rules + one Kev call) →
filters, RRF, duplicate collapse, per-page cap, pins → bge-reranker with section and page context → 6–8 chunks →
70B JSON claims → deterministic verify → render.

Why the final pipeline keeps our ingestion and retrieval: in our pipeline retrieval serves about 10 of 231 and 8 of
108 questions (the rest are SQL templates, refusals and ask-backs); adding his retriever was measured and added 3 false
positives; his embedder and reranker run on a teammate's GPU node over an SSH tunnel; his ingest code is not in git
(his note: it holds reviewed SFS values) and his more complete rebuilt index is not live yet because it scored lower
with his writer; switching our ~25 templates to his schema does not fit before the freeze. What would improve his
pipeline: our slot rules and ask-backs, deterministic answers from his own fact tables, a premise check before
retrieval, and the verify fixes his own note lists. The best long-term system: his ingestion and retrieval under our
gates, templates and checks.

## Open after this session

- Ghassen is about to push his ingestion code: the SFS values in it must go to a data file outside git first.
- On Jakob's 108, the final pipeline still trails Ghassen 70B (91 / 61) and Clef (88 / 66) on outcome and core;
  D15 (speed without a substrate) answers instead of asking back; D20 scores as wrong only because of the range line.
- After the event: delete the Clef install under `/mnt/SFS-qXNzBA6Y/clef` on the GPU node, `../wt-amine` (holds a
  copy of `.env`) and all copied indexes and kits under `../data/derived/teammates/`.
