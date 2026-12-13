# Design decisions: what we chose per component, and why

**As of `d44ec57` (4 Dec 2026).** Latest full run: C6, +17.0 with 28 false positives on 231 questions (at `ad16d4d`;
`d44ec57` adds the translation step in §5 and has not had a full run yet). The code is the ground truth; when this
page and the code disagree, the code wins and this page needs fixing.

One section per pipeline component. Each records the choice, the evidence behind it (numbers in
[experiments.md](experiments.md)), the alternatives that lost, and what is still open. **Status:** *decided* = measured
and settled; *provisional* = chosen on partial evidence; *open* = the experiment hasn't run yet.

Scoring used throughout: false positive (confident wrong answer) −3, correct answer or correct refusal +1, needless
refusal or clarification −0.5. Eval sets: practice train 10 + extra 10 + synthetic 211 (231 in total). test_5 is used
only at milestones, never for tuning.

Code paths below are relative to `src/sfs_assistant/`. Entry point: `pipeline.py::answer()`; batch runner `batch.py`;
chat UI `server.py` + `web/`; eval `eval/`.

## 0. Feature flags: code default vs what the runs used

Flags live in `config.py` (`Flags`) and can be overridden with `SFS_FLAG_<NAME>=0/1`. Each run's flags are recorded in
`../data/derived/runs/experiments.jsonl`.

| Flag | Default in `config.py` | C6 (best run) | Note |
|---|---|---|---|
| `use_dense` | **True** | False | **Mismatch.** Dense was measured and cut (§4), but the default is still on. Run with `SFS_FLAG_USE_DENSE=0` until the default is changed. |
| `use_reranker` | False | False | Never measured (§4). |
| `g3_router` | True | True | The 70B router (§2). |
| `use_llm_gate` | True | True | Runs the Kev + BM25 pipeline's gate and the 8B A/B gate on every question; they decide only when the router is down (§2). |
| `use_en_rewrite`, `use_template_path` | True | True | |
| `verify_8b_support` | True | True | Despite the name, the support check uses `SETTINGS.model_judge`, which defaults to the 70B. |
| `verify_70b_downgrade` | True | True | No effect with the default models: it only runs when the judge is not the 70B (`verify/checks.py`). |
| `thinking_pass`, `agreement_8b_70b`, `self_consistency` | off / 1 | off / 1 | Tier 2, not started. |
| `response_cache` | False | False | Eval only; `batch.py` refuses to run with it on. |

## 1. Ingestion and fact tables
| | |
|---|---|
| **Choice** | Deterministic PyMuPDF extraction into SQLite fact tables (product range, application, combinations, system matrix, catalogue articles and selection tables, hardboard pre-drilling, membrane pull-through, supersession, DoP, warranty) with validators (material-number format, truncation, row checks; failures are logged, never dropped silently). Pages go into FTS5 with a contextual header. Each document gets a role, date, version and `superseded_by` from rules. |
| **Code** | `ingest/` (`doc_rules.py`, `build_pages.py`, `tables.py`, `validate.py`, `load_supersession.py`, `schema.py`); queries in `retrieval/facts.py` |
| **Why** | The questions are mostly lookups (lengths, material numbers, which sleeve for which build-up). A wrong digit is a false positive, so these values must come from rows, not from an LLM reading a page. On train+extra the score went from −4.5 (C1) to +4.0 (C2) when the pipeline started answering from the tables. |
| **Lost** | LLM reading of tables at answer time (the 8B picked wrong selection rows: X09 false positive). |
| **Open** | Apertus vision for image-only tables (not run; only a few scanned tables are affected). |
| **Status** | decided |

## 2. Gates (decide whether and how to answer)
| | |
|---|---|
| **Choice** | Run in parallel: G1 rules (hard words like price and EAN refuse directly; soft words like "lieferbar" or "order" refuse only if G3 agrees), G2 SQL premise check (does this product or length exist?), G3 Apertus-70B router, and the English rewrite for retrieval. G3 is five one-token calls in parallel: the category question twice (letter order reversed, averaged), a question-type classifier, and a "does the question say what it is about?" question twice. G3 refuses only at p ≥ 0.90. Missing inputs (product, substrate, build-up) are detected by slot rules in the router. |
| **Code** | `gates/rules.py` (G1), `gates/premise.py` (G2), `gates/probes.py` (G3), `core/slots.py`; routing order in `pipeline.py` |
| **Why** | On 231 questions the router wrongly refuses **0** answerable questions and catches 33 of 55 out-of-scope ones, in about 0.3 s. The LLM only decides *what kind* of question it is; facts stay with SQL. The vagueness question makes vague questions ask back instead of answering. C6 (vagueness question plus slot-regex and language-detection fixes) raised correct clarifications from 6 to 12 and the score from −8 to +17. |
| **Lost** | The Kev + BM25 pipeline's 8B tool-call gate (`src/gate.py`, 48 answerable questions refused), rules alone (44), the 8B A/B logprob gate (18), an 8B swarm of yes/no questions (chance level: it says "no" almost every time), the 8B multiple-choice router (catches only 12). The Kev + BM25 pipeline's gate and the 8B A/B gate (`gates/llm_gate.py`) still run and are logged; they decide only when G3 is unavailable. |
| **Open** | the Kev + BM25 pipeline's V2 two-stage gate (on `main`, not merged here) has not been run on the 231 questions. A Kev-style LoRA decision model on Apertus-8B ties the 70B router on the 231 questions (0 wrongly refused, 33 caught); not used, since the gateway cannot serve adapters (experiments.md). |
| **Status** | decided |

## 3. Answer paths (SQL template vs RAG)
| | |
|---|---|
| **Choice** | A fixed if/elif router, first match wins: grounded refusal templates, then deterministic SQL paths (premise/trap, material number, range, hardboard pre-drilling, sleeve/fastener selection), clarifying-question templates, and RAG only for everything else. |
| **Code** | `paths/template.py`, `paths/selection.py`, `paths/hardboard.py`, `paths/refusal.py`, `paths/rag.py`; texts in four languages in `i18n.py` |
| **Why** | Each SQL path removed a class of false positives the RAG path produced (wrong selection rows, invented lengths, missing "n" suffix). Templates answer in about 1 s, in all four languages. |
| **Open** | Formal ablation (RAG-only on every question) not run yet. It gives the pitch its headline number: "what the SQL paths buy us". |
| **Status** | provisional (strong case evidence, ablation pending) |

## 4. Retrieval
| | |
|---|---|
| **Choice** | Entity pages (a recognised product code pins its own product sheet first, weight 3) + BM25 (FTS5) on the question + BM25 on the English rewrite, merged with RRF, then multiplied by a document-role prior; superseded documents are demoted ×0.3 (not filtered out). Top 8 pages go to the writer. |
| **Code** | `retrieval/search.py`; dense in `retrieval/dense.py`; reranker client in `retrieval/rerank.py` |
| **Evidence** | Adding bge-m3 dense vectors (C5): score −33, 43 false positives, against −8 and 33 without. More loosely related pages reach the writer, and it uses them. |
| **Lost** | Dense retrieval (bge-m3): cut. **But `use_dense` still defaults to True** (see §0). |
| **Open** | Reranker (bge-reranker-v2-m3): never measured; blocked on a GPU service. English-rewrite on/off ablation. Recall@k measurement. |
| **Status** | provisional |

## 5. Generation
| | |
|---|---|
| **Choice** | Apertus-8B writes structured claims: JSON with `answerable` (yes / partial / no) and at most 6 claims, each with an evidence id and a verbatim quote (≤ 100 characters). Apertus-70B judges them (§6). Since `d44ec57`, kept claims that are not in the question's language are translated by the 8B; a translation is kept only if its numbers and codes match and the 70B support check still accepts it against the same evidence; otherwise the verified original stays. The writer's free-text clarifying question is replaced by a slot template. |
| **Code** | `paths/rag.py` (`generate`, `translate_claims`, `rewrite_en`); models in `config.py` (`model_writer`, `model_judge`) |
| **Why** | The 70B decodes at about 10 tok/s, so a 400-token answer takes about 39 s. The 8B runs at about 160 tok/s. The 70B is used where only one output token is needed (gates, support checks), and there it is as fast as the 8B. Translation: in C6, 7 of 39 RAG answers to DE/FR questions came back in English; asking for the language inside the writer prompt made the 8B drop values, so translation is a separate, re-verified step. |
| **Open** | Tier 2 (thinking pass, self-consistency, 8B/70B agreement): not started. LoRA decision model: trained, ties the 70B router; not deployed (no GPU at runtime). |
| **Status** | decided (writer/judge split); translation step not yet measured in a full run |

## 6. Verification
| | |
|---|---|
| **Choice** | Per claim: quote fuzzy match ≥ 0.75 against the cited page, a number/code whitelist (every number and product code must be on the cited page), then a strict support check by the 70B (one one-letter call per claim, all in parallel; dropped below 0.35, "Hoch" needs ≥ 0.85). Unsupported claims are dropped, never the whole answer. SQL-template claims get only the whitelist check. A check after rendering turns the answer into "not documented" if any number is not in the evidence. |
| **Code** | `verify/checks.py`; post-render check and confidence rules in `pipeline.py` |
| **Why** | The lenient support prompt let "magnets" be described as "heaters" (p = 0.99). The strict prompt gives 0.0 on that case. |
| **Open** | A support call that errors drops the claim (fails closed, since C7). The "70B downgrade" step never runs with the default models. Ablation (which checks are needed) not run. Thresholds not yet calibrated on the stored evidence. |
| **Status** | provisional |

## 7. Evaluation
| | |
|---|---|
| **Choice** | Deterministic must-have and must-not checks, plus an Apertus-70B judge for paraphrases (`--judge`). Synthetic set generated with Opus at development time only ([synth-eval-set.md](synth-eval-set.md)). |
| **Code** | `eval/run.py`, `eval/scorer.py`, `eval/judge.py`, `eval/gate_eval.py`, `eval/datasets.py` |
| **Known weakness** | The judge misreads negations ("nicht aufgeführt"). Every false positive in the final analysis is checked by hand. |
| **Status** | decided |

## 8. Safety invariants (never relax these)
1. A product is called "nonexistent" only if its family table is fully validated **and** its code appears on no page; otherwise the answer is "not found" (`gates/premise.py`).
2. Numbers are re-checked after rendering (`pipeline.py`, `verify/checks.py::post_render_ok`).
3. `practice_set/SFS_test_set_5` is used only for milestone runs (`eval/run.py --include-test`), never for design, tests or prompts.
4. No SFS-derived content in the repo or in shared pages. Everything derived stays in `SFS_DERIVED_DIR`, which `config.py` refuses to accept inside the repo.
5. LoRA research uses only question → label pairs. Adapters may go to a private HF model repo (4 Dec evening: the earlier "never on the Hub" was our own caution, not an event rule; the training data has no SFS document text).
6. No response cache in the scored batch run (`batch.py` exits if `SFS_FLAG_RESPONSE_CACHE` is on).
7. Timestamps (`started_at`, `finished_at`, `duration_s`) are measured around the real pipeline call (`batch.py::timed_answer`).
