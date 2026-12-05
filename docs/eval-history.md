# Eval history: from the first skeleton to C26

**As of 4 Dec 2026, 23:00.** This page shows how the assistant improved over one day of building, run by run.
The figures come from the per-item run files in `../data/derived/runs/` (kept local, because they contain SFS
content), recomputed with one script, so every row uses the same outcome counting.
The *why* behind each design choice is in [decisions.md](decisions.md). Infrastructure measurements and the gate and Kev
experiments are in [experiments.md](experiments.md).

**Scoring.**
- Points: false positive (FP, a confident wrong answer) −3; correct answer or correct refusal/clarification +1;
  needless refusal or clarification −0.5.
- **Eval set:** practice train 10 + extra 10 + synthetic 211 = **231 questions**. About half expect "no answer":
  traps, prices, wind-load design and third-party products.
- **test_5** was never used for tuning.
- **Judge:** a deterministic must-have/must-not check, plus an Apertus-70B judge for paraphrases.
- **Latency:** measured per question (`started_at` → `finished_at`) against the live gateway.
- Item IDs (FS-…, SY-…) refer to the eval set; this page has no SFS facts.

## The curve at a glance (231-question runs)

| Run | Score | FP | Correct answers | Template-route answers | p50 latency |
|---|---|---|---|---|---|
| C4 (first full run) | +8.0 | 27 | 26 | 33 | 0.93 s |
| C6 | +17.0 | 28 | 29 | 37 | 1.24 s |
| C13 | +54.0 | 24 | 43 | 71 | 0.58 s |
| C18 | +75.0 | 20 | 49 | 88 | 0.77 s |
| **C22 (work committed as `4da2783`)** | **+78.5** | **20** | 50 | 92 | 0.56 s |
| C25 | +74.5 | 21 | 50 | 94 | 0.43 s |

Over the day the score went from +8 to +78.5 and FPs from 27 to 20. Correct answers nearly doubled (26 → 50), and
median latency halved.

**What made the difference: moving answers off the LLM and onto SQL templates.** Template-route answers rose from 33
to 94 of 231, and each one that replaced a free-text answer removed a source of wrong numbers.

## All runs

"Basis" is the HEAD commit recorded at run time ("+ wip" = plus the uncommitted work being measured). Work that held
up was committed right after its run, so a run's changes usually appear in the *next* commit (e.g. the C22 work is
commit `4da2783`). Runs on fewer than 231 questions were probes or early skeleton runs, so their
scores aren't comparable with the full runs.

| Run (tag) | Basis | n | Score | FP | Ans. ok | Ref. ok | Clar. ok | Needless ref. | Needless clar. | p50 / p95 s | What changed |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C0 `c0-no-tables` | `423c63d` + wip | 20 | −4.5 | 2 | 1 | 5 | 1 | 11 | 0 | 1.53 / 6.78 | Walking skeleton: retrieval + 8B writer + verifier, no fact tables. Codes were not resolved, so 11 needless refusals. |
| C1 `c1-tables` | `4578749` + wip | 20 | −4.5 | 2 | 1 | 5 | 1 | 11 | 0 | 2.76 / 12.1 | Fact tables built (10 SQLite tables + validators) but not yet used for answers. |
| C2 `c2-fixes` | `4578749` + wip | 20 | +4.0 | 2 | 6 | 5 | 1 | 5 | 0 | 2.48 / 10.5 | **First template answers** from SQL rows; needless refusals 11 → 5. |
| C3 `c3-selection` | `4578749` + wip | 20 | −5.0 | 4 | 4 | 5 | 1 | 5 | 1 | 1.58 / 4.60 | CL selection-table path; 2 new FPs from the selection filters. |
| C3 `c3-synth` | `6014f18` + wip | 211 | −54.0 | 40 | 16 | 71 | 0 | 50 | 1 | 1.16 / 4.90 | First run on the synthetic set: the harder, broader questions exposed many FPs. |
| C4 `c4-all` | `946368d` + wip | 231 | +8.0 | 27 | 26 | 84 | 4 | 50 | 9 | 0.93 / 3.17 | First full set: n-suffix resolution, trap answers with neighbouring lengths, selection filters. |
| C5 `c5-g3` | `e326744` + wip | 231 | −8.0 | 33 | 26 | 81 | 6 | 40 | 16 | 1.07 / 4.17 | G3 v2: Apertus-70B multiple-choice router. Fewer needless refusals, but more questions reached the answer paths, so more FPs. |
| C5 `c5-g3-dense` | `e326744` + wip | 231 | −33.0 | 43 | 31 | 78 | 6 | 32 | 16 | 1.32 / 3.67 | **bge-m3 dense retrieval ON: −25 points, +10 FP.** Loosely related pages fed the writer. **Cut.** |
| C6 `c6-vague` | `ad16d4d` + wip | 231 | +17.0 | 28 | 29 | 82 | 12 | 39 | 16 | 1.24 / 4.73 | Vague questions ask back (correct clarifications 6 → 12); build-up/CL regex fixes; language markers. |
| C7 `c7-lang-failclosed` | `95403b8` + wip | 231 | +19.5 | 27 | 29 | 82 | 11 | 38 | 17 | 0.84 / 2.91 | RAG claims translated into the question's language and re-checked; the support check **fails closed**. |
| C8 `c8-premise` | `95403b8` + wip | 231 | +16.0 | 28 | 30 | 82 | 11 | 39 | 17 | 0.87 / 3.02 | Trap answers: lengths written as "en 300 mm", decimal codes, rows without a length. 3 "FPs" were correct answers the scorer penalised for an extra true number. |
| C9 `c9-json-docintent` | `bf29280` + wip | 231 | (+80.5) | (8) | 15 | 82 | 13 | 29 | 16 | 0.98 / 4.30 | **Not comparable:** scored with an intermediate scorer that put 48 answers into partial/incomplete classes later runs do not use; FPs and correct answers both look different. Kept only as a warning about scorer changes. |
| C10 `c10-fixes123` | `4ba1f52` + wip | 231 | +26.5 | 32 | 40 | 81 | 13 | 21 | 17 | 0.83 / 3.82 | More answers (40) but also more FPs (32): fixes that opened paths too widely. |
| C9 `c9-plan-loop` | `4df4fbd` + wip | 231 | +23.5 | 25 | 29 | 82 | 12 | 44 | 15 | 1.19 / 4.40 | Parallel branch (plan loop): fewer FPs, many more needless refusals. |
| C9b `c9b-plan-loop` | `4df4fbd` + wip | 231 | +17.5 | 27 | 29 | 81 | 12 | 44 | 14 | 0.72 / 2.98 | Rerun of the same branch: shows the ±3 FP run-to-run noise. |
| C11 `c11-norepair` | `4ba1f52` + wip | 231 | +20.0 | 32 | 36 | 80 | 13 | 25 | 17 | 0.66 / 2.80 | Ablation: no JSON repair step. |
| C12 `c12-mine-on-85918cb` | `85918cb` + wip | 231 | +34.0 | 26 | 36 | 81 | 12 | 35 | 14 | 0.72 / 3.06 | Live test loop starts: relevance and wrong-product checks, scope and slot fixes. |
| C9d `c9d-paths` | `85918cb` + wip | 231 | +25.0 | 25 | 30 | 80 | 13 | 45 | 14 | 0.72 / 2.91 | Plan-loop paths, measured separately; merged where they held up. |
| C13 `c13-all-on-f2213dc` | `f2213dc` + wip | 231 | **+54.0** | 24 | 43 | 82 | 14 | 27 | 15 | 0.58 / 2.55 | **Milestone:** both branches merged; availability and warranty answers from tables; ETA/DoP/warranty document search. |
| C14 `c14-rounds89` | `431faf5` + wip | 231 | +58.5 | 22 | 43 | 81 | 14 | 30 | 14 | 0.55 / 2.51 | Loop rounds 8–9: unknown sizes, "also in other length?", compound build-up words, translation retry. |
| C15 `c15-tools-notin` | `182a731` + wip | 231 | +55.5 | 23 | 44 | 81 | 14 | 29 | 15 | 0.55 / 2.87 | Tools path; "not in the selection table" answers. One FP from writer variance. |
| C16 | `182a731` + wip | 231 | +63.0 | 22 | 46 | 81 | 15 | 26 | 16 | 0.70 / 2.34 | Loop rounds 11–12: deterministic paths for systems, installation, pull-through, tools. |
| C17 | `2f4f847` + wip | 231 | +64.5 | 23 | 47 | 82 | 16 | 24 | 15 | 0.52 / 1.86 | Rounds 13–14 (part). |
| C18 | `2f4f847` + wip | 231 | **+75.0** | **20** | 49 | 82 | 16 | 25 | 15 | 0.77 / 2.90 | **Milestone:** rounds 13–17: substrate-aware installation, product index, warranty, fire class from the DoP. |
| C19 | `8a6ccc5` + wip | 231 | +72.0 | 21 | 49 | 81 | 15 | 23 | 15 | 0.79 / 2.76 | Rounds 18–20 (part). |
| C20 | `8a6ccc5` + wip | 231 | +71.5 | 20 | 45 | 81 | 16 | 26 | 15 | 0.55 / 3.41 | Two-product guard regression (two items), found and fixed. Max 48 s: one gateway stall. |
| C21 | `8a6ccc5` + wip | 231 | +74.5 | 21 | 49 | 82 | 16 | 23 | 14 | 0.88 / 3.29 | Guard fixed. |
| C22 | `8a6ccc5` + wip | 231 | **+78.5** | **20** | 50 | 82 | 16 | 23 | 14 | 0.56 / 2.78 | **Best committed run.** Loop rounds 18–24: availability successors, two-product guard, CL definition. |
| C23 | `4da2783` + wip | 231 | +74.5 | 21 | 49 | 82 | 16 | 22 | 15 | 0.65 / 4.02 | Rounds 25–30. The −4 is one FP from writer variance (a condition sentence dropped). |
| C24 | `4da2783` + wip | 231 | +70.5 | 22 | 49 | 81 | 16 | 22 | 15 | 0.54 / 2.37 | Adds the conditions step. **Bug found:** the new describe path took over a range/material-number lookup (FS-003). |
| C25 | `4da2783` + wip | 231 | +74.5 | 21 | 50 | 81 | 16 | 23 | 14 | 0.43 / 2.32 | FS-003 fixed. The one remaining FP vs C22 (SY-177) is factually right; the scorer flags a true range start missing from the gold text. |
| C26 | `4da2783` + wip | 231 | +73.0 | 21 | 49 | 80 | 16 | 22 | 15 | 0.42 / 1.72 | "Länge 120", ETA via DoP, lineage path, same-material sibling lengths, material-line wrap. **p95 under 2 s for the first time.** Regression: the ETA→DoP path took a "is X in the ETA?" membership question (SY-019) → restricted to "which ETA?" questions. SY-039 refuse→clarify is probe drift (2 of 6 reruns refuse). |
| C27 | `4da2783` + wip | 231 | +75.0 | 21 | 51 | 80 | 16 | 22 | 15 | 0.44 / 1.83 | SY-019 back to correct. New regression: the isoweld tools path answered an ambiguous "setting tool for isoweld?" (SY-002) that should ask back → now asks back unless a welding word is used ("isoweld" itself contains "weld", which hid the check). FS-X10 FP→correct is writer variance. |
| C28 | `4da2783` + wip | 231 | +75.5 | 21 | 50 | 81 | 17 | 23 | 14 | 0.47 / 2.22 | **Committed.** SY-002 now asks back (+1 vs C22). The only regression vs C22 is SY-177: a factually correct "length not documented" answer (range checked by hand against the product sheet) that the scorer flags for the true range start missing from the gold text. All other FPs identical to C22. |
| C29 | `08ee4e2` + wip | 231 | +78.0 | 20 | 50 | 81 | 17 | 24 | 14 | 0.36 / 2.08 | Rounds 40-42. Gain is noise: FS-X10 FP to correct via retrieval drift ("Magnetset"). One deterministic regression, SY-156 (TPR length formula now asked for the substrate), fixed for C30. Membrane guard eligible on 0 items. |
| C30a | `0ebecd2` + wip | 231 | +71.5 | 22 | 50 | 80 | 17 | 24 | 13 | 0.45 / 2.27 | Rounds 43-48, 70B router. SY-156 fixed (deterministic). New FPs are noise: FS-X10 writer variance, SY-154 probe drift (calculation p 0.889 < 0.9). |
| C30k | same snapshot | 231 | **+82.0** | 20 | 52 | 80 | 19 | 22 | 15 | 0.36 / 2.03 | **Kev router** (our fine-tuned Apertus-8B, one call ~0.19 s) instead of three 70B probes. Fixes SY-148, SY-154, SY-193 (FP in both 70B runs); breaks SY-051 and SY-181 (both fixed deterministically for C31). Gates p95 0.55 s vs 1.03 s. 0 Kev errors. |
| C31 | `0ebecd2` + wip | 231 | **+86.0** | 19 | 51 | 80 | 21 | 22 | 15 | 0.39 / 1.74 | Kev is the default router (70B fallback, 0 used). Rounds 49-65: SY-051 and SY-181 fixed. FS-X05 regressed (Aquapanel plate question asked for the deck; fixed for C32). New FP FS-X10 is writer variance. |
| C32 | `0ebecd2` + wip | 231 | **+92.5** | **18** | 53 | 80 | 21 | 21 | 14 | 0.36 / 1.96 | **Committed.** Rounds 66-72 + FS-X05 fix. No new FP, no regression. FS-X10 back to correct (writer variance), SY-017 kept (writer variance), FS-X05 partial (deterministic). 0 Kev fallbacks. |
| C33 | `2e10a9b` + wip | 231 | +89.0 | 19 | 53 | 80 | 21 | 21 | 14 | 0.37 / 1.80 | Rounds 73-82. Not committed: the only change in FP is FS-X10 ("Magnetset") flipping back to FP (writer variance; it has flipped in every run since C29). SY-204 successor answer now deterministic. No code regression. |
| C34 | `2e10a9b` + wip | 231 | +82.0 | 20 | 50 | 80 | 21 | 23 | 14 | 0.51 / 3.15 | Rounds 73-93. **Two deterministic bugs found:** SY-136 (None in the new CL lower-bound code raised, answer lost) and SY-013 (a plate code counted as the "named fastener", so an extra sentence contradicted the cited row: FP). Both fixed for C35. Gateway slow during this run (latencies not comparable). |
| C35 | `2e10a9b` + wip | 231 | +89.0 | 19 | 53 | 80 | 21 | 21 | 14 | 1.80 / 15.83 | Rounds 73-108 + C34 fixes (SY-013, SY-136 correct again). Only new FP: FS-X10 (writer variance). No deterministic regressions; one traceback (duplicate `PAIR` name in selection.py, fixed after). Gateway degraded during both runs (latency not comparable). Not committed (FP 19 > 18). |
| C36 | `2e10a9b` + wip | 231 | **+104.5** | **15** | 53 | 80 | 24 | 22 | 13 | 0.36 / 1.70 | Standing-FP work + loop rounds 109-124. Fixed deterministically: SY-021/SY-211 (ask which product for "ça"/"cette plaquette"), SY-042 (singular "welche Länge" asks CL), SY-194 (range + which screw). Nonexistent-length answers now labelled not_documented (7 items reclassified, still FP: judge objects to the range ends / nearest mat-nos). One new deterministic FP: SY-045 (drill through the sleeve hit the new pre-drill template), fixed before commit together with the "vite" side effect from the loop regression diff. 0 timeouts, 0 Kev fallbacks. |
| C37base | `66363dc` | 231 | +107.0 | 14 | 53 | 80 | 24 | 23 | 13 | 0.45 / 2.17 | Baseline of the FP push (5 Dec night). All 14 FPs adjudicated by hand: 4 real (FS-X09 pointer instead of a loose combination, SY-056 aerated-concrete fasteners, SY-101, SY-159 hardboard variant), 8 judge/scorer artifacts (correct answers flagged for range ends or nearest lengths), 2 arguable (SY-037, SY-076). |
| C38 | `66363dc` + wip | 231 | **+142.0** | **6** | 57 | 85 | 25 | 21 | 13 | 0.40 / 1.86 | The 4 real FPs fixed: TIA loose combination from the sheet's combination table, membrane-variant choice for FI-P-16,0, hardboard variant filter, "which fasteners for <substrate>" from the System and Product Overview (+ catalogue extras, hedged), pumice branch, cm→mm, "BS-6,1 300" read as BS-6,1×300, premise check for "RP50n Tülle in 200 mm". Expert-style wording for nonexistent lengths. |
| C39 | `66363dc` + wip | 231 | +134.5 | 9 | 58 | 85 | 24 | 18 | 13 | 0.40 / 1.56 | Newest document wins for article numbers (catalogue 2025 → product sheet V3.01, 142 numbers, cited note); drill-through-sleeve FR Info 2019/008; corrosion/painted (ETA Durocoat). FS-X07, FS-X08, SY-017, SY-045 now correct. New FPs: SY-211 (paint regex matched "p**laqu**ette", fixed), SY-056 (judge rejects the catalogue extras, which the catalogue does list), FS-X10 (writer variance). |
| C40 | `66363dc` + wip | 231 | **+147.0** | 7 | **60** | 85 | 25 | 18 | **9** | 0.42 / 2.75 | + CL band → length from the product sheet (TPR-6,3, BSA-N-4,8, ASTL), ETA-wide questions (working life, covered substrates) from the ETA's own sections, "womit setzen" = setting tool, two-part diameter + tool answers, a plate's screw partners without asking for the substrate, Sika private-label sheets excluded from the number rewrite, paint regex fix. 0 FP on the 20 practice questions. Adjudicated: 1 real (SY-089 incomplete: fixed for C41), 6 judge/scorer artifacts (SY-034, SY-037, SY-047, SY-056, SY-085, SY-172). p95 includes a gateway slowdown at the start of the run (the first FS items took 4–4.5 s). |
| **C41 (`871ba2b`)** | `493027b` + wip | 231 | **+153.0** | **6** | **63** | 85 | 25 | 17 | 9 | 0.41 / 1.56 | SY-089 (a plate's screws + its sheet description, no CL ask) and SY-194 (length + screw question back to the range path) fixed. The 6 remaining FPs are the same 6 adjudicated judge/scorer artifacts as in C40: correct answers flagged for listing nearest lengths or range ends (SY-047, SY-085, SY-172), a table band read as a novel value (SY-037), catalogue-listed extras the synthetic gold omits (SY-056), an incomplete but correct list (SY-034). Adjudicated FP: 0. Routes: 108 template, 13 RAG, 76 refuse, 34 clarify. |
| **C42 (`819cb68`, final)** | `819cb68` | 231 | +149.0 | 7 | 62 | 85 | 25 | 17 | 9 | 0.42 / 1.75 | Identical code to the commit (ETA trigger tightened, newest-wins now checks `docs.doc_date`). Every deterministic outcome equals C41. The one difference is FS-X10 ("Was ist das isoweld Magnetset?", RAG writer): a correct but short, over-cited answer, FP in C39 and C42, correct in C40 and C41. **Writer variance on one practice question, not fixed.** **test_5 (held out, run once at the end): 5/5 correct, 0 FP, max 1.75 s**; train 10/10. |
| C44 (`3b8340e`) | `3b8340e` | 231 | +154.0 | 6 | 63 | 85 | 25 | 16 | 9 | 0.37 / 1.65 | Accessory descriptions ("Was ist das isoweld Magnetset?") quoted from the catalogue's tools list instead of the writer: FS-X10 fixed for good. Same 6 adjudicated FPs. |
| C45-sc2 | `3b8340e` + flag | 231 | +151.0 | 6 | 61 | 85 | 25 | 18 | 9 | 0.37 / 1.43 | Self-consistency (2 writer samples, keep a claim only if both back it): no FP gain, 2 more needless refusals. Flag stays off. |
| C47 (`22fc883`) | `22fc883` | 231 | **+154.5** | **6** | 63 | 86 | 25 | 16 | 9 | 0.35 / 1.49 | Fixes from 32 fresh questions: isoweld plate per membrane, other-brand combinations, undocumented pairs on selection questions, French "compatible"/"pré-percer", stray "IF" code, own-sheet page pins for application questions (C46 regression SY-138). |
| C48 (`de197b6`) | `de197b6` | 231 | **+154.5** | **6** | 63 | 86 | 25 | 16 | 9 | 0.35 / **1.37** | Fixes from 30 more fresh questions: deck thickness filtered by each sheet's minimum (the one real FP found: 0.5 mm deck), "esiste da 76 mm" lengths, "used with sleeves". Same outcome as C47 on all 231. Fresh questions: 62, 0 FP after the fixes (hand-checked). |
| C50 (`5189a72`) | `5189a72` | 231 | +153.0 | 6 | 62 | 86 | 25 | 17 | 9 | 0.37 / 1.32 | Substrate limits from the product sheets (deck/board/slab thickness, concrete grade, stainless, aluminium = not documented), sleeves are plastic (PP/PA6), "0,75 mm" no longer read as CL 75. SY-017 lost to writer variance. |
| C51 (`6ef9305`) | `6ef9305` | 231 | **+154.5** | **6** | 63 | 86 | 25 | 16 | 9 | 0.35 / 1.45 | + stainless filters the CL selection rows, OSB/plywood as timber. Same outcome as C48 on all 231. Fresh questions: 112 (4 batches), 0 FP after the fixes (hand-checked). |
| C52–C53 | `c386c73`, `095e4e6` | 231 | +154.5 | 6 | 63 | 86 | 25 | 16 | 9 | 0.36 / 1.40 | Fixes from false-trigger probes: stainless filter per selection row, steel decks above the per-sheet max quoted not allowed, timber thickness needs a board word, membrane/insulation makers not treated as another brand, insulation thickness not read as a slab. Same outcome as C51. |
| C54 (`49a2271`) | `49a2271` | 231 | **+154.5** | **6** | 63 | 86 | 25 | 16 | 9 | 0.35 / **1.36** | + grade and slab thickness together, "replacement for the IG-6,0" to the successor path. Same outcome as C51. 0 FP on the 20 practice questions. Fresh: 112 questions in 4 batches, every real FP found was fixed (answers read in full on first run, later runs diffed); one imprecise writer answer remains (FX-02). Max latency on fresh questions 2.1 s. |
| **C55 (`59e88d0`, final)** | `59e88d0` | 231 | **+154.5** | **6** | 63 | 86 | 25 | 16 | 9 | 0.35 / **1.36** | + "Stahlbeton" is concrete; limits without a "which" word. Full-text diff against C54: no changed answer on the 231 template routes or on the 112 fresh questions. 0 FP on the 20 practice questions. |

## Milestones: what moved the curve

1. **Fact tables before LLMs (C0 → C2).** The first skeleton (retrieval + 8B writer) refused 11 of 20 practice
   questions because it could not resolve product codes. Deterministic PDF parsers into 10 validated SQLite tables,
   plus SQL→template answers, turned −4.5 into +4.0 on the same 20 questions. This set the rule for the rest of the
   day: **numbers come from rows, never from generated text.**
2. **The synthetic set (C3 → C4).** 211 harder questions written against real pages showed 40 FPs that the 20 practice
   questions could not. Every later decision was measured on all 231.
3. **Router and retrieval ablations (C5).**
   - The Apertus-70B multiple-choice router (1 output token, permutation ensemble) replaced the 8B gates: 0 in-scope
     questions wrongly refused.
   - Dense retrieval (bge-m3) was measured at −25 points and cut. Plain BM25 with an English rewrite won.
4. **Ask back instead of guessing (C6).** Vague questions get a clarifying question (correct clarifications 6 → 12).
5. **Language and fail-closed verification (C7).** Verified claims are translated into the user's language and checked
   again. A failed support check drops the claim instead of passing it. p50 dropped below 1 s.
6. **Live test loop (C12 → C22).** Every 5 minutes: run random real-world prompts, look at what's wrong, fix it, and
   measure a full run every few rounds. Over 24 rounds this added deterministic paths for:
   - systems
   - installation
   - pull-through
   - tools
   - availability (with successors)
   - warranty
   - DoP / fire class
   - hardboard pre-drilling
   - CL definition

   The free-text route shrank from ~40 to ~20 answers. Score went +34 → +78.5 and FP 26 → 20.
7. **Measure before committing (C19 → C25).** A run is committed only if its FP count is not above the last committed
   run and no regression is deterministic. Writer variance (±1 FP) and judge flips are marked per item, so noise is
   not read as progress or as a regression.
   This caught three real regressions before commit:
   - two-product guard (C20)
   - describe path over-matching (C24)
   - cross-material sibling lengths (C25)
8. **A trained 8B router (Kev, side track).** A LoRA + pointer-head adapter on Apertus-v1.5-8B ties the 70B router on the
   231 questions (0 wrongly refused, 33 caught) and beats it on held-out question types (0.83 vs 0.65); see
   [experiments.md](experiments.md). Being retrained and hosted on a GPU server for a runtime comparison.

## What did not work

| Tried | Result | Kept? |
|---|---|---|
| bge-m3 dense retrieval | −25 points, +10 FP (C5) | Cut |
| Plan-loop branch alone (C9 runs) | Fewer FPs but +15 needless refusals | Only the paths that held up |
| No JSON repair (C11) | No gain | Repair kept |
| Wider answer paths (C10) | +11 answers, +7 FP | Narrowed again |
| Retrieval aimed at the ETA document for system-only questions (loop round 32) | Still refused; memos ranked first | Reverted, not shipped unmeasured |
| Sibling lengths across materials (C25) | Points a stainless request at carbon steel (SY-202) | Restricted to the same material |

## Known limits of the measurement

- **Noise.** The 8B writer, the 70B judge and the router probe all vary run to run. Identical code moves ±1–2 FP
  (C9 vs C9b; C22 vs C23).
- **Strict gold text.** The scorer's hard flags count a true but un-golded number as an FP. C8 (3 items) and C25
  (SY-177) were checked by hand against the source tables.
- **Synthetic distribution.** The synthetic set is generated, not SFS's own mix. The 20 practice questions remain
  the closest proxy for the hidden set.
