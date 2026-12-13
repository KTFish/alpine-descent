# Experiment log

**Full run-by-run history C0–C26: [eval-history.md](eval-history.md).** As of `d44ec57` (4 Dec 2026): no full run since C6 (`ad16d4d`); the translation step added in `d44ec57` is not yet measured on the 231 questions. The "why" behind each choice is in [decisions.md](decisions.md).

Every run is listed here with commit, config, metrics and latency. Raw per-item outputs stay local in `../data/derived/runs/`, because they contain SFS content. Metrics are explained in `src/sfs_assistant/eval/`.

Score: FP −3, correct answer or correct refusal +1, needless refusal or clarification −0.5. **Target: 0 false positives, p50 < 5 s, ceiling 20 s.**

## Infrastructure measurements (4 Dec)

| What | Result |
|---|---|
| 8B short answer (12 prompts) | p50 0.26 s, p95 0.36 s |
| 8B A/B gate (`max_tokens=1`, logprobs) | p50 0.12 s, p95 0.14 s |
| 70B, 60 tokens (12 prompts) | p50 2.75 s, p95 3.5 s |
| 70B × 12 parallel | 2.44 s wall, 0 errors |
| 70B-thinking (≈470 tokens) | ≈ 8 s; reasoning inside `<\|inner_prefix\|>…<\|inner_suffix\|>` in the content |
| 8B-thinking | ≈ 1.3 s; reasoning in a separate `reasoning` field |
| `logprobs` / `top_logprobs` | supported on 8B and 70B; distributions very peaked, so calibration is needed |
| Image input (`image_url` data URI) | accepted by the gateway |
| 70B decode speed | **≈10 tok/s** (400 tokens = 39 s). A 900-token JSON answer timed out at 25 s → 70B must not write long outputs |
| 8B decode speed | ≈160 tok/s (400 tokens = 2.4 s) |
| Decision | **8B writes the claims, 70B judges them** (1-token logprob checks, prefill only, parallel). Cross-model check: the writer never verifies itself |
| Finding | Without documents, 8B gave a confidently wrong definition of a basic product term. Grounding and gates are required. |

## Runs

| Date | Tag | Commit | Sets | Score | FP | Answer ok | Refusal ok | Clarify ok | Citation acc. | p50 / p95 s | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 12-04 | c6-vague | ad16d4d | 231, G3 + vague-question clarify, build-up/CL regex fixes, plate rows, language markers | **+17.0** | 28 | 29 (+6 partial) | 82 | 12 | 0.89 / 0.76 | 1.24 / 4.71 | Best so far. Vague questions now ask back (correct clarifications 6 → 12); FR still weakest (−6.5, 7 FP) |
| 12-04 | c5-g3-dense | e326744 | 231, G3 v2 router, bge-m3 dense ON | −33.0 | 43 | | | | 0.85 / 0.69 | 1.32 / 3.60 | Dense retrieval adds loosely related pages; writer uses them → more FP. Cut (but `use_dense` still defaults to True in `config.py`) |
| 12-04 | c5-g3 | e326744 | 231, G3 v2 router, dense off | −8.0 | 33 | 26 (+7 partial) | 81 | 6 | 0.84 / 0.71 | 1.07 / 4.05 | Fewer needless refusals (40 vs 50) but more FP: G3 lets more questions reach the answer paths. Both C5 runs ran concurrently |
| 12-04 | c4-all | 946368d | train+extra+synth (231), judge v2, no dense | +8.0 | 27 | 26 (+7 partial) | 84 | 4 | 0.87 / 0.73 | 0.93 / 3.15 | First run on the full set: n-suffix fix, neighbouring lengths for traps, SQL selection + hardboard paths. FP analysis pending |
| 12-04 | c3-synth | 6014f18 | synth (211) | −54.0 | 40 | 16 (+8 partial) | 71 | 0 | 0.83 / 0.67 | 1.16 / 4.67 | First run on the synthetic set |
| 12-04 | c3-selection | 4578749 + uncommitted | train+extra (20) | −5.0 | 4 | 4 | 5 | 1 | 1.00 / 1.00 | 1.51 / 3.37 | 4 FP; template route used on 3 of 20 |
| 12-04 | c2-fixes | 4578749 + uncommitted | train+extra (20) | +4.0 | 2 | 6 (+1 partial) | 5 | 1 | 0.89 / 0.78 | 2.47 / 6.92 | First run with template routes (2 of 20); needless refusals 11 → 5 |
| 12-04 | c1-tables | 4578749 + uncommitted | train+extra (20) | −4.5 | 2 | 1 | 5 | 1 | 1.00 / 0.67 | 2.51 / 9.33 | Same outcomes as C0 |
| 12-04 | c0-no-tables | 423c63d + uncommitted | train+extra (20), no lang hint, judge on | −4.5 | **2** | 1/11 | 5/5 | 1/1 | 3/3 doc+page | 1.53 / 3.26 | No fact tables yet → codes unresolved → 11 needless refusals. FP 1: the 8B writer distorted a paraphrase ("magnets" → "magnetic heaters"); the lenient support check let it through (p=0.99). FP 2: incomplete answer at High confidence. → strict element-wise support prompt (v2) |

**C7** `c7-lang-failclosed` (95403b8, translated RAG claims, dense off by default, support check fails closed): **+19.5**, 27 FP, p50 0.84 s, p95 2.9 s. One crash (product rows without a length in the trap path).
**C8** `c8-premise` (trap fixes: "TPR-6,3 en 300 mm" read as a length, numbers inside known codes checked as part of the code, crash fix): **+16.0 raw**, 28 FP. Hand check: 3 of the new FPs (SY-022, SY-085, SY-202) are correct premise answers that meet every gold fact; the scorer penalises extra correct numbers (the documented range) or the judge misreads them. Counted as correct refusals: about +28, 25 FP. Two RAG flips (SY-028, SY-040) look like run-to-run variance of the writer.


## Gate prompt probe (4 Dec, 20 practice questions, 8B A/B logprob)
| Prompt | Technical in-scope questions with p(in) ≥ 0.5 | Out-of-scope (price, wind load, third-party) p(in) |
|---|---|---|
| v1 "strict intake classifier" | 8 of 14 (several at 0.00–0.27) | 0.00 |
| v2 + "decide only the topic, not whether the answer is known" | 14 of 14 at ≥ 0.88 except the article-number lookup (0.00) | 0.00 |
| v3 = v2 with letters swapped | worse (position bias) | 0.00 |

Shipped: v2 plus an explicit "article/material number lookup" in scope. Logprob gates are very sensitive to the prompt wording. Each wording change needs a measured run.

## G3 v2: probe swarm vs multiple-choice router (4 Dec, 33 labelled practice-style questions, not test_5)
Idea (team): instead of one scope yes/no, ask several small questions about the kind of question.

| Variant | Result | p50 |
|---|---|---|
| 8B yes/no probes ("is this commercial / a calculation / third-party?"), 4 prompt formats | **chance level on positives**: the 8B answers "no" almost always, in every format; only the scope probe works (9/10) | 0.1 s |
| 8B one multiple-choice question (5 categories), zero-shot / few-shot | 27/33 / 28/33 | 0.10–0.14 s |
| **70B one multiple-choice question, zero-shot** | **32/33** | **0.17 s** |

Finding: with 1 output token (prefill only), the 70B is as fast as the 8B. The swarm idea survives as a parallel
**permutation ensemble** (same multiple-choice question, letters reversed, averaged against position bias) plus a
parallel question-type classifier. Shipped as G3 v2 (`gates/probes.py`): refuses only at p ≥ 0.90; the G1
off-topic rule ("no domain word") now refuses only if G3 does not see a technical question.

### Gate eval, 231 questions (train + extra + synth; traps count as in scope, the SQL premise check handles them)
| Gate | In-scope wrongly rejected | Out-of-scope caught (of 55) | Reject F1 | mean ms |
|---|---|---|---|---|
| G1 rules only | 44 | 29 | 0.45 | 0 |
| The Kev + BM25 pipeline's gate (8B tool call) | 48 | 37 | 0.53 | 383 |
| A/B logprob 8B (prompt v2) | 18 | 41 | 0.72 | 116 |
| G3 v2 router on 8B | 1 | 12 | 0.35 | 123 |
| **G3 v2 router on 70B** | **0** | 33 | **0.75** | 299 |
| G3 v2 70B + G1 rules (hard/soft split) | **0** | 33 | **0.75** | 390* |

\* measured while a full eval ran on the gateway. Before the hard/soft split, the rules added 3 wrong rejections
(questions like "is product X available in length Y?", "can I still order it?", "bestellen möglich?" ask whether a product exists, not about buying it). Now
ambiguous words (lieferbar, order, bestellen, stock) refuse only if G3 agrees; price/EAN/currency refuse directly.
Shipped: G1 (hard) → G3 70B router → G1 soft/off-topic only with G3 agreement. The 22 out-of-scope questions the
gate lets through still reach the grounded answer paths (mostly "not documented").

## Ablations: status
1. Template path vs RAG-only: **not run.**
2. Retrieval: bge-m3 dense **measured and cut** (C5, −33 vs −8). Reranker **never measured** (blocked on a GPU service). English rewrite on/off and recall@k: not run.
3. Verification (number whitelist → + 70B support check; which checks are needed, FP vs needless refusals): **not run.**
4. Gate: **done**, see the gate eval table above; the 70B router replaced the 8B gates. The V2 filter gate (on `main`) not yet measured on the 231 questions.
5. Agentic path (Apertus-70B calling the SQL/search tools itself vs the fixed router): not run.
6. Tier 2: thinking pass, self-consistency, 8B/70B agreement and the hallucination probe not started. LoRA decision model (Kev-style, Apertus-8B): trained, see below. Matches the 70B router; not wired in (no GPU at runtime).

## Kev decision model on Apertus-v1.5-8B (4 Dec, HF Jobs A100, 35 min, about $1.50)
Kev (github.com/jaredpalmer/kev @0588f85) with the parlamentsthemen Apertus patch plus our delimiter fix: a LoRA rank-16 adapter plus pointer heads on the frozen base, trained on 870 question → label records (category, question type, underspecified; written by a Claude agent from the practice-set style, no test_5) + 2,500 replay records from Kev's public suite, 2 epochs. Loss went from 1.5 to 0.35. Apertus v1.5 is multimodal; the job extracts a text-only checkpoint first and runs transformers 5.26. The adapter was never uploaded; the private job dataset was deleted afterwards.

| | Kev 8B (trained) | 70B router (G3) | 8B router (untrained) |
|---|---|---|---|
| Held-out 108, category accuracy | **0.889** | 0.806 | 0.769 |
| Held-out, question-type accuracy (technical only) | **0.826** | 0.652 | 0.478 |
| Held-out, refuse at p ≥ 0.90: false refusals / caught of 39 | 1 / **22** | 0 / 20 | 0 / 6 |
| 231 eval questions, refuse at p ≥ 0.90: wrongly refused / caught of 55 | **0 / 33** | **0 / 33** | 1 / 12 |
| 231, p ≥ 0.70 | 5 / 37 | | |

Calibration on the dev split: temperature 1.29 (slightly overconfident); ECE 0.04 on held-out. With that temperature, p ≥ 0.90 catches 30 instead of 33.

**Read:** a trained 8B adapter does as well as the 70B router on our questions, and better on the in-distribution held-out set (question types especially). The held-out set comes from the same generator as the training data, so the 231 eval questions are the fairer comparison: a tie. **Not used at runtime:** the gateway cannot serve a LoRA adapter, and we have no GPU for the batch run. It stays a result for the report: the routing decision can move from a 70B to an 8B on a single GPU. Inference latency per question was not measured.


## FP push, 5 Dec night (C37base → C42)

Goal set for the night: adjudicated FP ≤ 4 of 231 in two consecutive runs, 0 FP on the 20 practice questions,
correct answers ≥ 53, needless refusals not up, p95 ≤ 2 s.

| Run | Score | FP raw | Correct answers | Needless ref. / clar. | p95 |
|---|---|---|---|---|---|
| C37base | +107.0 | 14 | 53 | 23 / 13 | 2.17 s |
| C41 | +153.0 | 6 | 63 | 17 / 9 | 1.56 s |
| C42 (final, `819cb68`) | +149.0 | 7 | 62 | 17 / 9 | 1.75 s |

**Adjudication of the FPs left in C41/C42 (read by hand against the cited pages):**
- **Scorer or judge artifacts (4):**
  - SY-047, SY-085, SY-172: correct answers marked down for naming the nearest documented lengths or the range ends.
  - SY-037: the selection table's "bis CL 105 mm" band was read as a new value.
- **Depend on how extra facts are scored (2):**
  - SY-056: the catalogue's product index (p. 12) does list IGF-S-T25-8,0 and LBS-S-T25-8,0 for aerated concrete,
    but the synthetic gold omits them.
  - SY-034: a correct but incomplete fastener list for pumice concrete.
  - Open question for SFS: are extra documented facts penalised?
- **Writer variance (1):** FS-X10 is FP in 2 of 4 runs, with the answer text changing between runs.

**Result:**
- **Met:**
  - p95 ≤ 2 s.
  - Correct answers 63/62 vs 53.
  - Needless refusals down.
  - No deterministic FP.
  - The held-out test_5 (run once, at the end): 5/5, 0 FP.
- **Not met:** 0 practice FP in every run, because of FS-X10 (2 of 4 runs).

**Route mix (C41):** 108 template/SQL answers, 13 RAG, 76 refusals, 34 clarifications. Most answers no longer depend
on the LLM writer, which is why the FP count became stable between runs.

**Benchmarks added:**
- `scripts/bench_products.py`, the 34 product questions: 27 correct answers + 7 correct refusals, 30/34 cited,
  p95 0.5 s.
- `scripts/bench_retrieval.py`, the 15-question dev gold: gold page hit@8 11/15, hit@20 12/15, MRR 0.48.
  The hybrid retriever is not pushed, so there is no measured comparison yet.

**Newest document wins, deterministically (`paths/newest.py`):**
- The DE/IT catalogues (2024-11-15 / 2025-10-27) list older article numbers for 142 fastener rows than the product
  sheets V3.01 (2026-02-26).
- Catalogue numbers are rewritten to the sheet's number only where `docs.doc_date` says the sheet is newer, with
  a cited note. Sika private-label sheets are excluded.

**Not done:**
- An agentic multi-step writer and context compression. The FPs at the start came from deterministic paths and
  the scorer, not from the writer's context, and a multi-step loop adds latency and more room for unsupported
  claims.

## Writer size: Apertus-8B vs Apertus-70B (5 Dec, 03:25, `819cb68`, only `SFS_WRITER_MODEL` changed)

| Writer | Score | FP | Needless refusals | p95 | Writer-route answers: median / max |
|---|---|---|---|---|---|
| apertus-v1-5-8b (C42) | **+149.0** | **7** | 17 | **1.75 s** | 1.1 s / 3.7 s |
| apertus-v1-5-70b (C43-writer70b) | +110.5 | 18 | 13 | 9.1 s | 6.5 s / 21.8 s |

**What changed with the 70B writer:**
- **New FPs:** it answers more readily. 8 questions the 8B correctly refused became FPs:
  - a third-party adhesive and a third-party EPDM membrane
  - an undocumented pull-out value
  - an RP75 length that does not exist
  - "fine?" pair checks
- **Fixed:** 4 questions (FS-X10, SY-044, SY-158, SY-203).
- **Needless refusals:** 4 fewer.
- **Latency:** answers on the writer route took about 6× longer.

**Decision:** the 8B stays the writer. A "70B only when the 8B fails" fallback would act on exactly the refusals that
became FPs, so it was not built. For this task, a larger writer trades the uncertainty handling SFS scores for
coverage.

## Night push: stress test with fresh questions (5 Dec, 04:00–05:50)

**Goal:** find false positives the 231 tuned questions no longer show. Two batches of new questions were written
without looking at the pipeline's answers first: 32 (`fresh_v1`, DE/EN/FR/IT, including traps) and 30 (`fresh_v2`).
How they were checked:
- Every answer was read in full on its first run.
- Suspicious numbers and lists were checked against the database tables (e.g. deck thickness minima, sleeve
  materials, pull-through range).
- Later runs were compared on route and the first 100 characters of each answer, and changed answers were read
  again. The question files live under
`data/derived/bench/` (outside the repo).

**Runs on the 231 questions:**

| Run | Change | Score | FP | Correct answers | Needless refusals / clarifications | p95 |
|---|---|---|---|---|---|---|
| C42 | baseline (`819cb68`) | +149.0 | 7 | 62 | 17 / 9 | 1.75 s |
| C44 | accessory descriptions from the catalogue's tools list (`3b8340e`) | +154.0 | 6 | 63 | 16 / 9 | 1.65 s |
| C45 | + self-consistency, 2 writer samples (flag) | +151.0 | 6 | 61 | 18 / 9 | 1.43 s |
| C47 | + fresh-question fixes (`22fc883`) | **+154.5** | **6** | 63 | 16 / 9 | 1.49 s |
| C48 | + deck thickness, existence-verb lengths, "used with sleeves" | **+154.5** | **6** | 63 | 16 / 9 | **1.37 s** |
| C50 | + substrate limits, sleeve material, decimal-comma build-up (`5189a72`) | +153.0 | 6 | 62 | 17 / 9 | 1.32 s |
| C51 | + stainless in CL selection, OSB as timber | +154.5 | 6 | 63 | 16 / 9 | 1.45 s |
| C52–C53 | + stainless filter per row, steel decks above the per-sheet max quoted not allowed, timber needs a board word, membrane/insulation makers not "foreign" | +154.5 | 6 | 63 | 16 / 9 | 1.40 s |
| C54 (`49a2271`) | + grade and slab thickness together, "replacement for the IG-6,0" to the successor path | +154.5 | 6 | 63 | 16 / 9 | 1.36 s |
| **C55 (final, `59e88d0`)** | + "Stahlbeton" is concrete; limits apply to any wording except one unnamed screw ("La vite va bene …") | **+154.5** | **6** | 63 | 16 / 9 | **1.36 s** |

C48 and C51 have the same outcome as C47 on all 231 questions (C50 lost SY-017 to writer variance), and every fresh-set fix landed. The 6 FPs left in C44–C48 are the same 6 adjudicated judge/scorer artifacts as in C41 (SY-034, SY-037, SY-047,
SY-056, SY-085, SY-172).

**Self-consistency (C45): off.** The writer was sampled twice, and a claim was kept only if both samples backed it.
FPs stayed at 6, and two correct answers became refusals. The FPs no longer come from the writer, so the
cross-check only removed coverage.

**What the fresh questions found:**
- **Batch 1, 32 questions:** 0 FP. Five weak answers, all fixed in C47:
  - an undocumented pair (BS-4,8 with IR-82×40) answered as a bare "nothing found"
  - "which isoweld plate for EPDM" asked for the substrate
  - "compatible with aerated concrete" and "pre-drill?" in French went to the writer, which refused them
  - "Hilti screws with RP50n" asked "which product?"
  - "IF/IG-C-82×40" also resolved a stray "IF" to IF-70×70
- **Batch 2, 30 questions:** **1 real FP**, fixed in C48. "Welche Schraube für Trapezblech 0,5 mm?" listed all 11
  steel-deck fasteners from the system overview. The product sheets allow 0.5 mm only for BS-S-6,1; the others need
  at least 0.6–1.5 mm. The new `paths/deck_thickness.py` filters on each sheet's minimum deck thickness. Two more
  answers were weak:
  - "La DT-S-4,8 esiste da 76 mm?" said "up to 89 mm" instead of "76 is not listed; nearest 64 / 89"
  - "Can the IR2-4,8 be used with sleeves?" asked "which product?"
- **A regression C46 caught:** SY-138 ("IF/IG-C-82×40 per supporti rigidi? numero materiale?") lost its own product
  sheet from the evidence once the stray "IF" was gone. Questions about application or surface now pin page 1 of the
  named product's own sheet, plus its range page when a material number is asked.

- **Batch 3, 30 constraint-carrying questions** (C50, `5189a72`): the same FP class, in five forms. The system
  overview's per-substrate list was returned while the question's limit was ignored:
  - "Holz mit nur 15 mm Schalung": every timber sheet requires min. 18 mm
  - "Beton C8/10": min. C12/15
  - "40 mm thick concrete slab": min. 40–60 mm
  - stainless only
  - an aluminium deck answered as steel
  `paths/deck_thickness.py` now filters `product_application` by the stated limit, quotes each sheet's own wording
  ("min. 0,7 mm; max. 2×1,25 mm"), and says "not documented" when nothing qualifies. Two more real FPs:
  - "bac acier de 0,75 mm ?" was read as a 75 mm build-up, from the comma of 0,75
  - the writer called BS-S-4,8 a "stainless sleeve"; every sleeve sheet gives PP or PA6 (`paths/sleeve_material.py`)
- **Batch 4, 20 questions:** 0 FP once two fixes were in:
  - stainless now also filters the CL selection rows
  - OSB and plywood count as timber, as in the slot map; CEN TS 17659 also requires OSB ≥ 18 mm

- **False-trigger probes** (questions built to fire the new paths wrongly), each fixed and tested:
  - group-level stainless filtering let carbon IR2-4,8 rows through ("IR2-4,8, IR2-S-4,8" is one table group)
  - "max. 2×1.25 mm" was read as allowing a single 2 mm deck; such decks are now quoted as "not clearly documented"
  - membrane and insulation makers (Bauder, Soprema) triggered the other-brand refusal
  - an insulation thickness was read as a concrete slab thickness ("Rockwool … on concrete 160 mm")
  - two limits in one question ("C20/25 de 50 mm") fell back to the unfiltered list
  - "Stahlbeton" counted as steel and concrete, which fell back to the unfiltered list
  - a limit without "which" ("Schraube für Trapezblech 0,5 mm?") was refused

**Still open after the night:**
- FX-02 "Welche Edelstahlschraube für Porenbeton?": a writer answer that also names the carbon LBS-8,0 and cites
  plate sheets. The substrate-limits path covers steel, timber and concrete, not aerated concrete.
- Writer variance on SY-017 (correct in some runs, refused in others). FW-19 went deterministic in C54.
- Ask SFS (Sat 10:00–12:00, Discord) whether extra documented facts count against an answer. Four of the six
  remaining scorer FPs depend on that.
- Kev router access for the Kev + BM25 pipeline; push `feat/retrieval` so the hybrid retriever can be measured with
  `scripts/bench_retrieval.py`.

**Lesson:** the remaining FP risk sits in deterministic paths that answer a broader question than was asked (a
list without the user's constraint). Fresh, constraint-carrying questions find these. Rerunning the tuned set does
not.
