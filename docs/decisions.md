# Design decisions: what we chose per component, and why

One section per pipeline component. Each records the choice, the evidence behind it (numbers in
`docs/experiments.md`), the alternatives that lost, and what is still open. **Status:** *decided* = measured and
settled; *provisional* = chosen on partial evidence; *open* = the experiment hasn't run yet.

Scoring used throughout: false positive (confident wrong answer) −3, correct answer or correct refusal +1, needless
refusal or clarification −0.5. Eval sets: practice train 10 + extra 10 + synthetic 211 (231 in total). test_5 is used
only at milestones, never for tuning.

## 1. Ingestion and fact tables
| | |
|---|---|
| **Choice** | Deterministic PyMuPDF extraction into SQLite fact tables (product range, selection tables, hardboard pre-drilling, compatibility, supersession) with validators (material-number format and cross-check, row counts). Pages go into FTS5 with contextual headers. |
| **Why** | The questions are mostly lookups (lengths, material numbers, which sleeve for which build-up). A wrong digit is a false positive, so these values must come from rows, not from an LLM reading a page. When the pipeline started using the tables (C1 → C2), the score went from −4.5 to +4.0 on train+extra. |
| **Lost** | LLM reading of tables at answer time (8B picked wrong selection rows: X09 false positive). |
| **Open** | Apertus vision for image-only tables (not run; only a few scanned ETA tables are affected). |
| **Status** | decided |

## 2. Gates (decide whether and how to answer)
| | |
|---|---|
| **Choice** | G1 rules (hard words like price and EAN refuse directly; soft words like "lieferbar" or "order" refuse only if G3 agrees) → G2 SQL premise check (does this product or length exist?) → G3 Apertus-70B multiple-choice router (asked twice with reversed letter order and averaged, plus a question-type classifier, one token each, in parallel). Jan's gate is still called and logged, but it no longer decides. |
| **Why** | On 231 questions the router refuses **0** answerable questions and catches 33 of 55 out-of-scope ones, in about 0.3 s. The LLM only decides *what kind* of question it is; facts stay with SQL. |
| **Lost** | Jan's 8B tool-call gate (48 answerable questions refused), rules alone (44), the 8B A/B logprob gate (18), an 8B swarm of yes/no questions (chance level: it says "no" almost every time), the 8B multiple-choice router (catches only 12). |
| **Open** | End to end, the run with G3 scored worse (−8 vs +8): more questions reach the answer paths, and some of them answer wrongly. The fix belongs in the answer paths and verification, not in a stricter gate. |
| **Status** | decided (gate); end-to-end effect being analysed |

## 3. Answer paths (SQL template vs RAG)
| | |
|---|---|
| **Choice** | Deterministic SQL paths first (premise/trap, material number, range, hardboard pre-drilling, sleeve/fastener selection), grounded refusal or clarification templates, and RAG only for everything else. |
| **Why** | Each SQL path removed a class of false positives the RAG path produced (wrong selection rows, invented lengths, missing "n" suffix). Templates answer in about 1 s, in all four languages. |
| **Open** | Formal ablation #1 (RAG-only on every question) not run yet. It gives the pitch its headline number: "what the SQL paths buy us". |
| **Status** | provisional (strong case evidence, ablation pending) |

## 4. Retrieval
| | |
|---|---|
| **Choice** | Entity-first (a recognised product code pins its own product sheet first) + BM25 on the English rewrite. |
| **Evidence** | Adding bge-m3 dense vectors (C5): score −33, 43 false positives, against −8 and 33 without. More loosely related pages reach the writer, and it uses them. |
| **Lost** | Dense retrieval as configured (being cut unless a re-weighting fixes it). |
| **Open** | Reranker (bge-reranker-v2-m3): blocked, because the GPU PC we planned to use for it ran out of disk. English-rewrite on/off ablation. Recall@5 measurement. |
| **Status** | provisional |

## 5. Generation
| | |
|---|---|
| **Choice** | Apertus-8B writes structured claims (JSON with quote and source per claim, at most 6 claims). Apertus-70B judges them. |
| **Why** | The 70B decodes at about 10 tok/s, so a 400-token answer takes about 39 s. The 8B runs at about 160 tok/s. The 70B is used where only one output token is needed (gates, support checks), and there it is as fast as the 8B. |
| **Open** | Tier 2 research (thinking pass, self-consistency, 8B/70B agreement, LoRA): on hold until the false-positive checkpoint is met. |
| **Status** | decided (writer/judge split); Tier 2 not started |

## 6. Verification
| | |
|---|---|
| **Choice** | Quote matching against the cited page, a number/code whitelist (only codes of known product families), and a strict per-claim support check by the 70B (one one-letter call per claim, all in parallel). Unsupported claims are dropped, never the whole answer. A check after rendering makes sure every number traces back to a verified claim. |
| **Why** | The lenient support prompt let "magnets" be described as "heaters" (p = 0.99). The strict prompt gives 0.0 on that case. |
| **Open** | Ablation #3 (which checks are needed) not run. The support threshold is not yet calibrated on the stored evidence. |
| **Status** | provisional |

## 7. Evaluation
| | |
|---|---|
| **Choice** | Deterministic must-have and must-not checks, plus an Apertus-70B judge for paraphrases. Synthetic set generated with Opus at development time only. |
| **Known weakness** | The judge misreads negations ("nicht aufgeführt"). Every false positive in the final analysis is checked by hand. |
| **Status** | decided |
