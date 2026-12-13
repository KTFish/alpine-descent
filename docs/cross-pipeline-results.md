# Cross-pipeline results: all four team pipelines on all benchmarks

**As of 5 Dec 2026, 11:20.** Every team pipeline ran **untouched** from its own pushed branch, on the same machine, against
the same Apertus gateway, on three benchmarks. This page has every number, compares the four approaches stage by stage,
and ends with the plan for the one pipeline we ship. **Updated 15:00** with the final decision (§1, §6, §9, §10).
No SFS document text is on this page: only question IDs, counts and short descriptions of the question constraints.

Also in this folder: [benchmarks/](benchmarks/README.md) (the raw metrics of every run), [the final pipeline as a
diagram](final-pipeline-diagram.pdf).

| Pipeline | Branch @ commit | Engine name in the chat dropdown |
|---|---|---|
| **Kev-gated core** (Alpine Descent core) | `feat/core-pipeline` @ `2d4985b` | `alpine` |
| **Hybrid RAG**, 70B writer (its own configuration) | `engine/hybrid-rag-70b` @ `4a4f087` | `hybrid70b` |
| **Hybrid RAG**, same code with the 8B writer | same | `hybrid8b` |
| **Kev + BM25** (Kev gate + BM25 + 8B) | `feat/jev-binary-filter-design` @ `57686fe` | `kev_bm25` (the hybrid index), `kev_bm25_fields` (the benchmark DB, 108 only) |
| **Clef runtime**, Clef + hybrid retry (its new default) | release `clef-hybrid-runtime-v1` @ `6bfc4ad` | `clef` |
| **Clef runtime**, Standard 8B (`--pipeline baseline`) | same | `std8b` |
| Benchmark kit, typed-facts pipeline (older release) | release `team-benchmark-rev3-repaired-r1` | (no longer in the dropdown) |

---

## 1. Summary

**Final pipeline: Kev-gated hybrid RAG (engine `alpine`, commit `ad40700`):** the core pipeline's front end (SQL premise check, Kev router, ask-backs,
~25 SQL templates, statement checks) + the ingestion pipeline and retrieval as a second search list (weight 2.0) + the
fixes from the 108-case benchmark, with a Kev-only gate: no keyword lists. Measured (§9, §10): 231 +154.0 / 7 FP, 65 correct
answers; the 108-case benchmark 77 / 56 / 33 (outcome / core / strict); products 34/34, 0 FP (D with keyword rules, §9). Config C (§7) was the starting point of
this combination; D (§9) is what shipped.

**Deployment:** the whole final pipeline runs on the GPU node, next to the hybrid index (`/srv/sfs-index`), Kev (:8009)
and its embedder + reranker (:8088), all bound to 127.0.0.1. The chat UI reaches it through an SSH tunnel. The local PC
setup (§11) is the fallback. The ingestion pipeline code is now in the repo (`src/ingest`, `src/common`); all 819 files
are accounted for (588 read, 147 skipped on purpose).

1. **No pipeline wins everywhere. Each one is best on the set its author tuned on.** Ours wins our 231 (+153.0, 6 FP). Clef
   wins its home 108 (66 correct core answers). Over the 108, the hybrid RAG + 70B pipeline generalises best: it is strong on
   both halves (the benchmark's own cases and the practice/product cases) and has the fewest wrong facts and answered traps.
2. **On the SFS-style set (231: traps, prices, under-specified questions that need an ask-back) only our pipeline is safe.**
   Every other pipeline gives 58 to 95 confident wrong answers there (about 48 to 73 after removing abstentions the scorer
   counted as answers). The cause is architectural: they always retrieve
   and write, and none of them has slot rules that ask back for a missing substrate or build-up thickness.
3. **The ingestion pipeline and retrieval are the best we have (the claim holds).** On the benchmark's gold pages the hybrid retriever puts
   the right page at rank 1 for 63 of 87 cases, against 29 for ours and 40 for the Kev + BM25 pipeline's. Ours is better on the hybrid pipeline's own 15-question gold and
   80× faster. The two are complementary: together they reach 80 of 87.
4. **The 108-case benchmark found 3 real false positives in our template paths** that our own 231 never exercised: an undocumented
   board thickness (8 mm), an undocumented membrane thickness (2.5 mm), and a variant suffix (`×50-B`) answered with the
   plain `×50` row. They are the same class as the night-push fixes: a constraint in the question is ignored.
5. **A simple router between pipelines does not beat ours.** Offline simulation on the 231 (ours alone: +153.0 / 6 FP):

   | Route to Hybrid | 8B writer | 70B writer |
   |---|---|---|
   | our RAG answers only | +145.0 / 8 FP | +145.0 / 8 FP |
   | everything except our templates | +91.5 / 27 FP | +67.5 / 34 FP |
   | our RAG answers and our "not documented" refusals | +127.5 / 16 FP | +97.0 / 25 FP |

   On the 108, "templates ours, rest Hybrid 70B" raised outcome 71 → 87 (old adapter rule), but kept our wrong facts and answered traps.
   Gains have to come from **components** (retrieval list, fixes), not from switching whole pipelines.

**Decision (done, §9 and §10):** ship our front end as the single final system, with the 3 constraint fixes and with
The hybrid retriever as a second search list in our RAG path (measured in time: D, §9). The G1 keyword rules are off; Kev
decides those refusals (§10). Section 6 has the plan.

---

## 2. Results

### 2.1 The 108-case development benchmark (Revision 3, repaired index, its scorer)

Outcome = right kind of response (answer / ask back / not documented). Core = the core facts are right. Grounded = core
right **and** a supporting citation. Wrong fact = a forbidden claim or a technical value that contradicts the label
(this measure ignores citations). Traps = answered although the label says "not documented" or "ask back" (23 cases).

| Engine | Outcome | Core | Grounded | Strict | Wrong-fact cases | Traps answered | Needless refusals | p50 / p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| **Clef + retry** | 88 | **66** | **44** | 28 | 4 | 8/23 | 9/85 | 0.94 / 1.57 s |
| **Hybrid 70B** | **91** | 61 | 33† | 30† | 4 | 5/23 | **8/85** | 9.4 / 29.4 s‡ |
| Hybrid 8B | 82 | 43 | 26† | 24† | **2** | **4/23** | 18/85 | 1.59 / 2.49 s |
| Standard 8B | 75 | 54 | 35 | 21 | 4 | 11/23 | 19/85 | 0.65 / 1.20 s |
| **Ours** (before the fixes)§ | 77 | 54 | 35† | 31† | 9 | 7/23 | 21/85 | 0.35 / 1.72 s |
| **Ours, final** (§7)§ | 79 | 57 | 37† | 33† | 7 | 5/23 | 21/85 | 0.33 / 1.47 s |
| Kev + BM25 (the hybrid index) | 68 | 42 | 32† | 27† | 4 | 7/23 | 29/85 | 1.30 / 2.26 s |
| Kev + BM25 (the benchmark DB) | 63 | 42 | 14 | 11 | 2 | 11/23 | 30/85 | 1.13 / 2.15 s |
| typed-facts kit | 45 | 30 | 30 | 28 | n/a | n/a | 60/85 | 0.29 / 0.45 s |

† **Lower bound.** These engines cite pages from their own index. Each cited page is mapped to one passage of the benchmark DB
(`scripts/bench_dev108.py`), which loses some citations: several passages can share a page, our xlsx citations have no page,
and documents missing from its index can't be mapped. Outcome, core and wrong-fact counts don't depend on this mapping.
§ Scored with the corrected adapter rule (a sourced "not documented" answer = `insufficient_evidence`, §7). With the old
rule, which the other rows still use, "before the fixes" read 71 / 48 / 29 / 30 with 13 answered traps.
The final version's gain on this set is in-sample: the fixes were written from these labels.
‡ Measured while five benchmark runs shared the gateway. The 70B writer alone took 8 to 17 s per answer on an idle gateway.

**By question origin.** The benchmark's own cases (D-, B-, V1-, DEV-, 63) were only tuned on by the Clef runtime. The practice and product
cases (FS-, PQ-, 45) were tuned on by several of us.

| Engine | Benchmark-only: outcome / core / wrong | Practice + product: outcome / core / wrong |
|---|---|---|
| Clef | 54 / 44 / 3 | 34 / 22 / 1 |
| Standard 8B | 52 / 42 / 3 | 23 / 12 / 1 |
| **Hybrid 70B** | 50 / 31 / 4 | **41 / 30 / 0** |
| Hybrid 8B | 41 / 19 / 1 | 41 / 24 / 1 |
| Ours | 34 / 21 / 8 | 37 / 27 / 1 |
| Kev + BM25 (the hybrid index) | 33 / 18 / 2 | 35 / 24 / 2 |
| Kev + BM25 (the benchmark DB) | 29 / 20 / 1 | 34 / 22 / 1 |

The Clef and Standard 8B pipelines drop sharply off the benchmark's own cases (Standard 8B: core 42 → 12). Ours is weakest on those cases. The hybrid pipeline's is the most even.

**Our 9 wrong-fact cases on the 108, read one by one:**

| Case | What happened | Real FP? |
|---|---|---|
| D06 | 8 mm cover board: no 8 mm column is documented, but we said "pre-drilling recommended" | **yes** |
| D13 | membrane at 2.5 mm: we answered with the 1.5 mm row | **yes** |
| D20 | `BS-4.8×50-B`: we gave the material number of plain `×50` | **yes** |
| FS-009, D03, D15 | rpm question for one substrate (or none): we gave both rpm ranges (timber and steel) | extra fact; D15 should ask back |
| DEV-XLSX, D26 | right value plus extra values from the same row or table | extra fact |
| B03 | did not find the membrane row and asked back | no (missed answer) |

### 2.2 Our 231 eval (practice train 10 + extra 10 + synthetic 211; ~half expect no answer)

Points: false positive −3, correct (answer, refusal or ask-back) +1, needless refusal or ask-back −0.5. The 70B judge is used for
paraphrases. Same scorer and judge for all engines.

| Engine | Score | FP | Correct answers | Correct refusals | Correct ask-backs | Needless refusals | p50 / p95 |
|---|---:|---:|---:|---:|---:|---:|---|
| **Ours** | **+153.0** | **6** | **62** | 86 | 25 | 17 | 0.33 / 1.75 s |
| typed-facts kit | +41.5 | 0 | 3 | 89 | 2 | 98 | 0.24 / 0.43 s |
| Hybrid 8B | −54.5 | 58 | 31 | 78 | 17 | 23 | 1.44 / 3.19 s |
| Hybrid 70B | −77.0 | 64 (≈48 real) | 33 | 73 | 17 | 24 | 5.43 / 17.94 s |
| Clef + retry | −131.5 | 75 | 31 | 73 | 0 | 32 | 1.01 / 1.66 s |
| Standard 8B | −156.5 | 77 | 24 | 67 | 0 | 42 | 0.65 / 1.19 s |
| Kev + BM25 (the hybrid index) | −213.5 | 95 (≈56 real) | 15 | 71 | 0 | 36 | 1.95 / 3.33 s |

**How real are the other engines' FPs?** Our 6 were checked by hand before (scorer artifacts). For the others I read samples.
- **Kev + BM25:** 39 of its 95 are abstentions ("not in the excerpts", "aucune information") that its service returned on the
  answer route, so the scorer counted them as answers. About 56 remain.
- **Hybrid RAG:** 70B: 16 of 64 are worded abstentions, so about 48 remain. 8B: only 1 of 58 is a worded abstention. The ones read are real. It gives screw lengths for "160 mm insulation"
  without asking for the substrate. It answers "200 mm clamping length" with the wrong `DT-6,3` length. It claims "approved per
  EN 15804 for fire", which no source says. It describes `IWF-5,2` instead of saying the `×80` length doesn't exist.
- **Clef runtime:** 5 of Clef's 75 and 4 of Standard 8B's 77 are worded abstentions. In a sample of 8 Clef FPs, 5 are real: an answer
  where an ask-back is needed (which plate, which rivet length, which membrane) and an undocumented board thickness. 2 or 3 look
  like our scorer being strict (a correct maximum length; "no, SFS doesn't supply insulation" scored as an answer). Both runtimes
  return no ask-backs at all (0 correct ask-backs).

**Caveat:** the 231 is our home set. Its synthetic part was written to SFS's brief (half no-answer, traps, ask-backs), and we
tuned on it. It is still the closest proxy to SFS's hidden set that we have.

### 2.3 The 34 product questions (material number / pack-unit lookups; 7 nonexistent lengths)

"Material no. right" = correct + partial (partial = right material number but no pack unit, which this scorer
counts as not fully correct).

| Engine | Material no. right (with PU) | Correct refusals (of 7) | FP | Cited the right sheet | p50 / p95 |
|---|---:|---:|---:|---:|---|
| **Ours** | **27 (27)** | **7** | **0** | **30** | 0.22 / 0.31 s |
| Hybrid 70B | 27 (8) | 6 | 1 | 29 | 4.93 / 11.44 s |
| Hybrid 8B | 26 (2) | 6 | 2 | 27 | 1.75 / 2.09 s |
| Kev + BM25 (the hybrid index) | 26 (5) | 6 | 1 | 22 | 1.74 / 1.92 s |
| Clef | 15 (5) | 4 | 12 | 26 | – / 1.36 s |
| Standard 8B | 13 (4) | 3 | 8 | 21 | 0.70 / 1.71 s |
| typed-facts kit | 8 (8) | 7 | 0 | 8 | 0.23 / 0.34 s |

### 2.4 Retrieval only (no writer): is the gold page in the top k?

Gold (a): the core evidence pages of the 108-case benchmark (87 cases have one). Gold (b): the 15-question dev gold.
A hit means same file **and** same physical page.

| Retriever | benchmark gold R@1 / 5 / 8 / 20 | MRR | Hybrid-dev gold R@1 / 5 / 8 / 20 | MRR | p50 / p95 |
|---|---|---:|---|---:|---|
| **Hybrid RAG** (code match + BM25 + BGE-M3, RRF, bge-reranker) | **63 / 74 / 77 / 80** | **0.767** | 5 / 7 / 8 / 11 | 0.400 | 393 / 659 ms |
| Hybrid RAG with its core gate | 63 / 73 / 76 / 79 | 0.764 | 5 / 7 / 8 / 11 | 0.400 | 409 / 660 ms |
| Ours (page BM25 + entity pages, no EN rewrite in this test) | 29 / 51 / 54 / 56 | 0.452 | 3 / **10 / 11 / 12** | **0.433** | **5 / 10 ms** |
| Kev + BM25 (BM25, Kev boost) | 40 / 43 / 44 / 49 | 0.478 | 4 / 7 / 7 / 9 | 0.357 | 955 / 1398 ms |
| Benchmark kit (field FTS) | 31 / 40 / 42 / 47 | 0.406 | 4 / 4 / 4 / 6 | 0.280 | 12 / 24 ms |

Neither gold set favours its author: the kit's own search is the weakest on its gold, and the hybrid pipeline's trails ours on its own.
**Ours and the hybrid pipeline's together reach 80 of 87 and 12 of 15 at k = 8.** Only our search finds FS-009, FS-032, FS-X03 and FS-X07;
only the hybrid search finds 26 of the benchmark's own cases. Most of our answers don't use this search path at all: they come from SQL tables.

### 2.5 Ingestion (from the databases)

| | Ours (`sfs.db`) | Hybrid RAG (`sfs.sqlite`) | Benchmark kit (`fields-repaired.sqlite`) |
|---|---|---|---|
| Documents searchable | 359 of 819 (174 duplicates or old versions excluded on purpose; warranties and DoPs in tables) | 560 (147 skipped, 6,145 duplicate pages removed) | 677 (all 621 PDFs; 141 visual-only) |
| Search unit | 1,855 whole pages | 14,905 chunks (7,879 table rows, 718 sheet rows) | 46,170 passages |
| Newest wins | 57 docs `superseded_by` + 99 supersession rows | 11 docs `is_latest = 0` + 57 supersession rows + 57 product changes | revision field only, no superseded flag |
| Structured tables | **≈ 5,600 rows** (selection 1,563, articles 876, system 759, combinations 668, range 541, warranty 227, hardboard 172, isoweld 119, DoP 101) | ≈ 4,900 rows (articles 1,962, selection 807, range 334, …) | 98 typed facts |
| Images / OCR | no JPG indexed (OCR only for box-label photos in the chat) | docling OCR on 1,479 chunks, 42 JPGs | Tesseract on sparse pages; 273 files flagged for OCR review |
| XLSX | 9 | 10 (718 row chunks) | 10 (797 sheet passages) |

---

## 3. The four approaches, stage by stage

### 3.1 Ingestion

| | Approach | Strength | Weakness |
|---|---|---|---|
| **Ours** | PyMuPDF **whole pages** with a header; hand-written table parsers into **SQL fact tables** (range, articles, selection, combinations, hardboard, isoweld, DoP, warranty); supersession table from the FR Infos; aliases for product codes | exact rows for template answers; newest wins in the data | fewer documents searchable; no OCR in the index; page-level search |
| **Hybrid RAG** | **docling** layout parsing with OCR; chunks per section, **one chunk per table row** and per sheet row; page de-duplication across languages and editions; `is_latest` + supersession; BGE-M3 vectors | most complete, best retrieval; table rows are retrievable units | ingest code was not pushed this morning; it is now in our repo (`src/ingest`, `src/common`) |
| **Kev + BM25** | started with a PyMuPDF sliding window (1,200 characters, 19,495 chunks); now reads the hybrid index's SQLite chunks | simple | depends on someone else's index; loads 14,841 of 32,204 chunks |
| **Clef runtime** | full-corpus ingest of every format: Poppler layout text, OCR for sparse pages and JPGs, native XLSX/DOCX/PPTX, SRT cues; exact **source coordinates** (page, line range, sheet, cell) per passage; 98 validated typed facts | the most precise citations (cell-level); covers every format | no superseded flag; very few typed facts |

### 3.2 Routing (deciding answer / refuse / ask back, and which path)

| | Approach |
|---|---|
| **Ours** | Four gates in parallel: G1 rules (prices, wind-load design, small talk, third party; keyword lists off in the final, §10); G2 **SQL premise check** (does this product or length exist?); G3 **Kev**, our fine-tuned Apertus-8B decision model (LoRA + pointer heads, falls back to the 70B router); G4 **slot rules** that ask back when the substrate or build-up thickness is missing. Then a router picks one of about 25 deterministic **template paths** (material number, range, selection, hardboard, warranty, availability, ETA, …) or RAG. |
| **Hybrid RAG** | "core gate": our G1 rules plus one Kev call, no folder filtering. Every question that passes goes to retrieval → writer. No slot rules, so no ask-backs for missing inputs. |
| **Kev + BM25** | **Kev-8B gate** with its card set (6-way intent + 15 scope predicates) that maps the predicates to **folder soft-boosts** for BM25 (α = 2.0). Its own weights are private; here it ran its cards on our Kev weights. |
| **Clef runtime** | Routing happens **after** retrieval, on the evidence packet. **Clef** (Cloudflare clef-flash, Qwen3.5-9B base, Apache-2.0, its LoRA adapter, GPU) scores the packet pass / unclear / block. Pass → answer-only prompt; unclear → standard prompt; block → one hybrid retrieval retry → abstain. Unit-aware sheet routing for spreadsheets. |

### 3.3 Retrieval

| | Approach |
|---|---|
| **Ours** | Page-level BM25 on the question and on an English rewrite, plus entity pages for recognised codes (×3), plus a document-intent list (ETA / DoP / warranty for a named product); role prior; superseded pages demoted ×0.3. Dense search was tried and cut (−25 points, +10 FP in C5). 5 ms. |
| **Hybrid RAG** | Code match + BM25 + **BGE-M3 dense** + lookups, merged with **RRF**, then **bge-reranker-v2-m3**. Each chunk is scored with its section and with its whole page; at most 2 chunks per page; a speculative rerank starts before the gate returns; product links are followed. Embedder and reranker run as a GPU service (:8088). ≈ 400 ms. |
| **Kev + BM25** | BM25 (rebuilt per query) with exact 6–7 digit material-number and mm/cm boosts, a Product Sheets prior and the Kev folder boosts; top 5. |
| **Clef runtime** | Field-weighted BM25 (FTS5) + exact identifier lookups; the retry adds multilingual **E5-small** (ONNX, CPU) with RRF; 8 passages max. |

### 3.4 Generation and verification

| | Approach |
|---|---|
| **Ours** | Most answers are **templates filled from SQL rows** (no LLM wording for the numbers). RAG: Apertus-**8B** writes JSON claims, one short quote each. Deterministic checks (wrong product, board, build-up, CL band), then a 70B one-token support check per claim. Claims are translated into the question's language, rendered with citations and the confidence line, then a number check runs after rendering. 70B as the writer was tried: FP 7 → 18 and p95 1.75 → 9.1 s, so the 8B stays. |
| **Hybrid RAG** | Structured fact rows go first in the evidence. Apertus-**70B** writes JSON claims with evidence IDs and quotes. Deterministic `verify.py` (quote match, number and code whitelist, confused codes, wrong subject, row of another product or length). Very good on lookups that need reading (best core score on the 108), slow (8–17 s). |
| **Kev + BM25** | Apertus-8B free text over the top 5 chunks, its prompt with the README domain overview, `[file p.N]` citations, a table-length guardrail. No claim verification. |
| **Clef runtime** | Apertus-8B, temperature 0, answer-only vs standard prompt chosen by Clef; a verifier checks citation IDs; localized stock abstention; the typed-facts kit renders only validated facts (0 FP, but answers almost nothing). |

---

## 4. What worked, what didn't (across the team)

| Finding | Evidence |
|---|---|
| **Deterministic templates over SQL fact tables are what keeps FPs low** on SFS-style questions | ours: 6 FP on 231; every always-RAG pipeline: 58–95 |
| **Slot rules (ask back for substrate / thickness) matter** | only ours asks back reliably (25 correct ask-backs; the Clef runtimes 0); most of the hybrid pipeline's 8B FPs are guesses where it should ask |
| **Templates must check every constraint in the question** | our 3 real FPs on the 108 are all ignored constraints (board thickness, membrane thickness, variant suffix) |
| **Row-level table chunks + a reranker are the best retrieval** | Hybrid RAG R@1 63/87 vs 29–40 for the others |
| **A 70B writer reads tables better but is too slow** | Hybrid 70B core 61 vs 43 with the 8B; p50 9 s vs 1.6 s |
| **Free-text 8B RAG without claim checks is unsafe** | Kev + BM25: ≈ 56 real FP on the 231 |
| **Packet-level gating (Clef) helps only on home data** | Clef: best on its home 108, −131.5 / 75 FP on ours, 12 FP on products |
| **Tuning bias is large** | every pipeline is best on its author's set (§2.1 split, §2.2) |

---

## 5. Model inventory across the pipelines (for the report)

| Model | Version | Role | Who | Open weights |
|---|---|---|---|---|
| Apertus v1.5 8B | `apertus-v1-5-8b` (Keera gateway) | claim writer (ours), writer (Kev + BM25, Clef runtime), Hybrid 8B variant | all | yes |
| Apertus v1.5 70B | `apertus-v1-5-70b` | support check + judge (ours), writer (Hybrid RAG) | ours, Hybrid RAG | yes |
| Kev router | Apertus-v1.5-8B + our LoRA + pointer heads (`alpine-descent/sfs-kev-apertus8b`) | scope / intent gate | ours, the hybrid pipeline's core gate, the Kev + BM25 pipeline's cards | yes (our adapter) |
| BAAI/bge-m3 | HF | dense embeddings | Hybrid RAG | yes |
| BAAI/bge-reranker-v2-m3 | HF | reranker | Hybrid RAG | yes |
| Xenova/multilingual-e5-small | `761b726` | dense retry | Clef runtime | yes |
| Cloudflare/clef-flash + Clef LoRA adapter | `22b7550`, Qwen3.5-9B base, Apache-2.0 | evidence gate (answer vs abstain) | Clef runtime | yes; but it is a non-Apertus model taking the answer/abstain decision, which is a rule-4 risk |
| PP-OCRv4 (RapidOCR, ONNX) | – | box-label OCR in the chat | ours | yes |

---

## 6. Plan: the one pipeline we ship

**Final state (15:00):** engine `alpine` at `ad40700` = our front end + the ingestion pipeline and retrieval as a second
search list (weight 2.0) + the constraint fixes, Kev-only gate (no keyword lists). It runs on the GPU node next to
The hybrid index (`/srv/sfs-index`), Kev (:8009) and its embedder + reranker (:8088), all on 127.0.0.1; the UI reaches it
through an SSH tunnel; the local PC setup is the fallback. The plan below is the one from 11:20; the retriever item moved
from the roadmap into the shipped system (§9).

**Base: our `feat/core-pipeline`.** It is the only pipeline that is safe on SFS-style questions (6 FP vs 58+). It has
The batch file SFS needs (`started_at`, `finished_at`, `duration_s`, sources, KI Konfidenz) and the fastest answers
(p95 < 2 s), and it already uses Kev (Apertus fine-tune) and the 70B check. We bring in the other pipelines' work as
**components**, each measured on **both** the 231 and the 108-case benchmark before it ships.

### Before the freeze (target 13:00)

| # | Change | Taken from | Area | Gate to ship |
|---|---|---|---|---|
| 1 | **Fix the 3 constraint FPs** in template paths: an undocumented board-thickness column → "not documented"; a membrane-thickness mismatch in the pull-through table → "not documented"; a variant suffix (`-B`) → its own row or "not documented" | the benchmark labels | core pipeline | 231: FP ≤ 6, no score drop; 108: D06, D13, D20 fixed |
| 2 | **Answer only the asked substrate** for speed / rpm questions; ask back when none is given (FS-009, D03, D15) | the benchmark labels | core pipeline | same |
| 3 | Freeze; one final run of 231 + 108 + products for the report; dry-run SFS's batch file format | the 108-case benchmark | evaluation | real timestamps in the file |

### For the pitch and the report (from everyone's work)

- **Purposeful Apertus use:** Kev, a fine-tuned Apertus-8B router (the Kev + BM25 pipeline's and the core pipeline's training runs, card design); 8B writer + 70B checker.
- **Evaluation rigour:** three independent benchmarks, including **The 108-case benchmark with its own labels and
  scorer**, and the cross-team table above. That is honest evidence, including where we are weak.
- **Shipped from the roadmap:** the hybrid retriever as an extra RRF list in our RAG path (weight 2.0, §9), with its docling
  ingest (OCR, table-row chunks, more documents) now in the repo.
- **Roadmap ("what we would build next"):** the hybrid retriever as the fallback for our "not documented" refusals; the kit's cell-level source coordinates for citations; a combined
  retriever (measured: 80 of 87 gold pages at k = 8).
- **What didn't work:** always-RAG pipelines on trap questions; a 70B writer for latency; packet gating that overfits its
  home set; free-text answers without claim checks.

### Not shipped

- Clef: a non-Apertus model would take the core answer/abstain decision (rule-4 risk), and it overfits the 108-case benchmark.
- The hybrid pipeline's 70B writer: 8–17 s per answer.
- The Kev + BM25 pipeline's free-text writer: FP rate.
- Switching whole pipelines per question: the router simulation (§1.5) loses on the 231.

---

## 7. The final pipeline, measured (5 Dec, 11:55 to 12:05)

*Historic: B, shipped at 12:20, was superseded by D, the combination with the hybrid retriever (§9).*

Paired runs, same machine and gateway, all three started at once: **A** = `feat/core-pipeline` before the fixes
(`84b8826`), **B** = A + the constraint fixes, **C** = B + the hybrid retriever as an extra RRF list in our RAG search
(`SFS_FLAG_HYBRID_RETRIEVER=1`, the hybrid `/retrieve` on :8201, weight 2.0).

| Config | 108: outcome / core / grounded / strict | 108: wrong facts | 108: traps answered | 108: needless refusals | 231: score / FP | 231: needless refusals | Products: right / FP | 231 p95 |
|---|---|---:|---:|---:|---|---:|---|---|
| A (before) | 77 / 54 / 35† / 31† | 9 | 7/23 | 21/85 | +153.0 / 6 | 17 | 34/34 / 0 | 1.37 s |
| **B (shipped)** | **79 / 57 / 37† / 33†** | **7** | **5/23** | 21/85 | **+153.0 / 6** | 17 | **34/34 / 0** | 1.47 s |
| C (+ hybrid retriever) | 80 / 57 / 37† / 32† | 7 | 5/23 | 19/85 | +147.0 / 9 | 13 | 34/34 / 0 | 2.20 s |

The 108 numbers here are higher than in §2.1 (71 / 48) for A as well: `bench_dev108.py` now maps an answer that carries a
`refusal_category` (our sourced "not documented: … lists X, not Y") to `insufficient_evidence`, the same rule as our
own scorer. Before, those trap answers counted as answers. The other engines in §2.1 were scored with the old rule.

**Final re-run of B** (after the wording fix for a nonexistent variant: "BS-6,1×60-B is not listed; this length is
documented without the variant: BS-6,1×60 …", 12:20): 231 **+154.5 / 6 FP**, 63 correct answers, 16 needless refusals,
p50 0.36 s / p95 1.57 s; products 34/34, 0 FP. A vs B per item on the 231: 7 of 231 differ, no regression (4 hardboard
traps now say "not documented: documented thicknesses …" instead of a generic refusal; 3 RAG answers reworded).

**What B changes** (all deterministic, no model change):
- `core/codes.py`: a variant letter after the length is read ("BS-4.8×50-B" → its own row 2143937 / PU 3,000 instead of
  the plain ×50 row); a variant that does not exist ("BS-6,1×60-B") goes to the premise check's "not documented".
- `paths/pullthrough.py`: a named membrane at a thickness that is not in the table ("Fatrafol 810/V at 2.5 mm", listed
  only at 1.5 mm) → "not documented: listed only at 1.5 mm", instead of the 1.5 mm row's values.
- `paths/hardboard.py`: a cover-board thickness that is not documented ("8 mm Aquapanel", documented 6 and 12.5 mm) →
  "not documented" from the table, instead of falling through to RAG, which read the sheet as a yes.

**Why C is not shipped:** +4 correct answers on the 231 but 3 new false positives. One is clearly real: SY-091 "RP75
Tülle in 380" described the RP75n instead of saying the length does not exist. The FP rule wins. The hybrid retriever stays on
The roadmap and is behind a flag (`hybrid_retriever`, off).

**Still open on the 108 (B):** D20 is now correct but the range summary under it adds the longest version's material
number (scored as a value mismatch); FS-009 / D03 give both rpm ranges, as SFS's own expected answer for FS-009 does
("In Holz 300–700 U/min (in Stahl 1000–3000 U/min)"); D15 (speed, no substrate) gives both instead of asking back;
DEV-XLSX, D26, B03 as before.

## 8. The hybrid pipeline's new push (`e0a2c55`, 12:43): measured

Its writer and checks: each claim cites 1–3 items (product sheet first) and keeps only items that hold its fact; the
quote check also accepts a quote whose words sit on one table row; a material number from another variant's row
(colour, PVC / TPO / EPDM) is dropped; a "variant row" (product + named variant values → the one matching row) goes
first in the evidence; one material number per item, from its best source; broken writer JSON is read field by field;
retrieval keeps at most 3 chunks per document ahead of other documents. No ingest code in this push.

The 108-case benchmark, same scorer and adapter rule as §7 (12:45 to 12:53):

| Engine | Outcome / core / grounded / strict | Wrong facts | Traps answered | Needless refusals | p50 / p95 |
|---|---|---:|---:|---:|---|
| Hybrid 70B, before (`4a4f087`) | 91 / 61 / 33† / 30† | 4 | 5/23 | 8/85 | 9.4 / 29.4 s |
| **Hybrid 70B, new** | **91 / 67 / 45† / 41†** | 5 | 7/23 | 8/85 | **4.6 / 8.3 s** |
| Hybrid 8B, new | 83 / 42 / 31† / 29† | 2 | 5/23 | 16/85 | 1.7 / 2.4 s |
| Ours, final (§7) | 79 / 57 / 37† / 33† | 7 | 5/23 | 21/85 | 0.33 / 1.47 s |

Its own number (core 62 → 66, strict 28 → 38) reproduces. On this set it is now clearly ahead of us on correct answers
and citations.

The 231 and the products on `e0a2c55` (same scorer and judge as §2.2):

| Engine | 231 score / FP | Products: correct + partial / FP | 108 outcome / core / grounded / strict |
|---|---|---|---|
| Hybrid 70B, before (`4a4f087`) | −77.0 / 64 | 27 / 1 (§2.3) | 91 / 61 / 33† / 30† |
| Hybrid 70B, new | −125.0 / 81 | 6 + 20 / 2 | 91 / 67 / 45† / 41† |
| Hybrid 8B, before (`4a4f087`) | −54.5 / 58 | 26 / 2 (§2.3) | 82 / 43 / 26† / 24† |
| Hybrid 8B, new | −83.0 / 67 | – | 83 / 42 / 31† / 29† |
| Ours, final (D without keyword rules, §10) | +154.0 / 7 | 34/34 / 0 (D, §9) | 77 / 56 / – / 33 |

Its new commit gains on the 108 and loses on the 231: the change adds no ask-backs or premise check, which is where its
false positives on the 231 come from. Its newest commits, `7f31df1` (Kev-only gate, §10) and `7c44f40` (handover doc),
were not benchmarked.

## 9. The final pipeline is the combination (13:00): measured

Decision (5 Dec, 12:55): ship ours **with the ingestion pipeline and retrieval** behind our gates (config C) and fix what
C got wrong. Changes on top of §7 B: `FLAGS.hybrid_retriever` on (its service unreachable → our lists alone, retried
after 60 s); "RP75 Tülle in 380" read as RP75×380 so the premise check answers "not documented" (SY-091, C's real FP).

| Run (13:00–13:45) | 231 score / FP | 231 correct | 108 outcome / core / strict | Products |
|---|---|---:|---|---|
| B, ours alone (§7) | +154.5 / 6 | 63 | 79 / 57 / 33 | 34/34, 0 FP |
| C, this morning | +147.0 / 9 | 64 | 80 / 57 / 32 | 34/34, 0 FP |
| **D = C + RP75 fix, its list weight 2.0 (shipped)** | **+154.0 / 7** | **65** | 77 / 55 / 33 | **34/34, 0 FP** |
| D, weight 1.0 | +149.0 / 8 | 63 | 80 / 57 / 34 | – |
| D, weight 0.5 | +144.0 / 8 | 61 | 78 / 55 / 33 | – |

- D vs B on the 231: +4 correct answers its search finds and ours did not (isoweld upstand rules, warranty humidity,
  FEIN repairs, TPA50n overlap), −2 (SY-017, SY-058 refused), one more FP: SY-068 (ETA page count "32" is right for
  v1, the expected answer wants v2's 38 too).
- D vs B on the 108: in 4 cases (B08, B13, D29, FS-X05) its list pushes the page that held the answer out of the top 8;
  D09 gains an answer. Lower weights recover some of these on the 108 but lose on the 231; the 231 (SFS-style, FP
  first) decides, so the weight stays 2.0 (`SFS_HYBRID_WEIGHT` overrides it). Weights were compared on the same sets
  they are reported on, one run each: differences of 1–2 cases are within run-to-run noise.
- Runtime dependencies: Kev (:8009) and the hybrid pipeline's embedder + reranker (:8088, its service :8201). Both fall back (70B
  router, our search alone). For the final deployment the whole pipeline runs on the GPU node itself, next to its index
  (`/srv/sfs-index`), with every service on 127.0.0.1; the UI reaches it through an SSH tunnel. The local PC setup with
  tunnels (§11) is the fallback.

## 10. Keyword rules removed (14:55)

The G1 keyword rules (word lists for price, EAN, web shop, wind load, site weather) are switched off
(`keyword_rules=False`). Kev's category now decides those refusals. Final engine `alpine` at `ad40700`, run tag
`finalNoRules`. One run each, same scorer and adapter rule as §9:

| Run | 231 score / FP | 231 correct | 108 outcome / core / strict | 108 wrong-fact cases | 108 traps answered |
|---|---|---:|---|---:|---:|
| D with keyword rules (§9) | +154.0 / 7 | 65 | 77 / 55 / 33 | 7 | 5/23 |
| **D without keyword rules (`finalNoRules`, shipped)** | **+154.0 / 7** | **65** | **77 / 56 / 33** | 7 | 5/23 |

The difference is within run-to-run noise. A quick check showed one change in behaviour: an EAN question now gets the
material-number answer instead of "EAN not in the documents". That is a near miss, not scored as a false positive.
The hybrid pipeline made the same change to its own gate in `7f31df1`: Kev only; refuse when Kev says non-technical with
confidence ≥ 0.90; ask back when Kev says vague with ≥ 0.6 and no product is named.


The 34 product questions on the final version (rules off, 15:05): 27 correct + 7 correct refusals, 0 FP, cited 30/34 (run `finalNoRules.products`).

## 11. How to reproduce

All other pipelines run from git worktrees with their code untouched (one exception: on Windows, the service swaps
The Clef runtime's `selectors`-based pipe read for a thread-based one with the same timeout and checks), next to the repo, as local HTTP services (their code all lives in
a package called `src`, so they can't share one process with ours):

```bash
SFS_GPU_NODE=user@host bash scripts/engine_services.sh   # SSH tunnels (Kev :8009, embed/rerank :8088) + all services
uv run uvicorn src.sfs_assistant.server:app --port 8000   # chat; pick the engine under "Mehr / More"
uv run python -m scripts.bench_dev108 --engine <name>      # the 108-case benchmark (kit in ../data/derived/engines/kit/kit)
uv run python -m scripts.bench_products --engine <name> --out <file>
uv run python -m src.sfs_assistant.eval.run --engine <name> --sets train,extra,synth --judge --tag xeng_<name>
```

| Port | Engine | Started from |
|---|---|---|
| 8000 | chat UI (all engines) | this repo |
| 8201 / 8221 | `hybrid70b` / `hybrid8b` | `../wt-hybrid`, index copied from the GPU node's `/srv/sfs-index` |
| 8202 / 8212 | `kev_bm25` / `kev_bm25_fields` | `../wt-kev-bm25` |
| 8203 / 8213 | `clef` / `std8b` | `../wt-clef`, Clef worker on the GPU node under `/mnt/SFS-qXNzBA6Y/clef` (model and adapter only) |

Per-item outputs (they contain SFS text, so they stay out of git): `../data/derived/engines/runs/`,
`../data/derived/runs/xeng_*`, `../data/derived/engines/retrieval/`. Offline analyses: `wrongfacts.py`, `split108.py`,
`hybrid108.py`, `hybrid231.py`, `fp_split.py` in the same runs folder.

**Measurement notes.**
- Latencies were measured with several runs sharing the gateway, so they are pessimistic.
- The Kev + BM25 pipeline's gate ran its cards on our Kev weights, because its own weights are private.
- **Data flow:** the hybrid pipeline's runs send question and passage text to the embed/rerank service on the GPU node (`SFS_GPU_NODE`).
  Clef runs send evidence packets to the Clef worker there over SSH. Nothing is stored on the node except the hybrid pipeline's
  index copy (already there) and the Clef model and adapter under `/mnt/SFS-qXNzBA6Y/clef`. Delete both after the event.
- Standard 8B reproduces its published reference (75 / 54 / 35 / 21 vs 74 / 52 / 35 / 21).
- Its older kit release contains only the typed-facts pipeline, not the reference one.
- The Kev + BM25 pipeline's Revision 3 numbers reproduce too (63 / 42 / 14 / 11 vs its 69 / 45 / 15 / 11).
