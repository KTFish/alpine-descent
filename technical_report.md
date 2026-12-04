# Technical report: SFS flat-roof fastening assistant

Trusted answers from SFS product documents with Apertus, for the person on the roof.

- **Code:** `[public repo URL]`
- **Team:** Alpine Descent (Ghassen Zaara, Jan Karaś, Ahlem Trabelsi, Amine Cheikhrouhou, Jacob Behrendt)
- **Challenge:** SFS, Product Knowledge Assistant: trusted answers from technical product documentation
- **Event:** Hack Apertus, Basel, 4 and 5 December 2026
- **Demo:** `[demo video link]` (≤ 2 min)

## 1. Summary

A roofer stands on a flat roof, holds a box of fasteners and types the product code into a phone: "can I use this on wood?". The answer is in one of 819 SFS documents (product sheets, catalogues, yearly technical memos, approvals) in German, English, French or Italian. A wrong answer here is expensive: a fastener in the wrong substrate can fail in a storm. SFS therefore asked for an assistant that cites the document and page for every statement, says "not documented" rather than guess, asks back when a key input is missing, and follows the newest document when two disagree.

Our assistant treats the documents as two different things. **Numbers and product data** (lengths, article numbers, which sleeve and fastener fit a given roof build-up, minimum substrate thickness, pre-drilling, availability, warranty) are parsed once into checked SQLite tables and copied into the answer from a table row, never typed by a language model. **Everything else** (installation, system questions, approvals) goes through search and Apertus: Apertus-8B writes short claims with a verbatim quote, and Apertus-70B checks each claim against the cited page with a one-token yes/no. A claim that fails a check is dropped. Before any of this, a router we fine-tuned on Apertus-8B (Kev) decides in about 0.2 s whether to answer, ask back or refuse.

On our evaluation set of 231 questions (20 SFS practice questions and 211 harder synthetic ones, about half of which should get no answer), the score rose from +8 with 27 false positives at the first full run to **+104.5 with 15 false positives** (run C36), with a median answer time of **0.36 s** and 224 of 231 answers under 2 s. On 200 new questions that no one had tuned on, the assistant chose the expected outcome (answer, ask back or no answer) in **145 of 200** cases. Among the 20 answers it gave where a refusal or question was expected, we found 3 clear false positives; the other 62 answers are not graded yet (Section 4).

Three answers as the user sees them (product codes replaced by placeholders):

```
Für CL 150 mm auf Beton: Tülle XX-50×120 mit Befestiger YY-6,3×130 (Art.-Nr. 1234567, VPE 500)
(Flachdach-Katalog 2025, S. 1xx).
KI Konfidenz: Hoch

What is the build-up thickness (clamping length CL in mm)? Then I can select the exact sleeve and fastener length.

Je n'ai trouvé aucune information fiable à ce sujet dans la documentation SFS.
Veuillez contacter le support technique SFS.
Confiance IA: Faible
```

## 2. Architecture

![How the assistant answers a question](figures/fig_system.png)

| Component | Function | Deployment |
|---|---|---|
| Ingest | Text of every page with a header (document, version, page); fact tables parsed from the product sheets and catalogue selection tables and validated (article numbers unique and cross-checked, lengths match the code, row counts match); a curated supersession table | Once per document release, CPU only, no model |
| Gates | Keyword rules (price, EAN, wind-load design), a premise check in SQL (does this product and this length exist?), the Kev router, slot rules (is the substrate or build-up missing?) | CPU + Kev on one GPU |
| Fact-table answers | Fixed templates in four languages: lengths and packaging, sleeve + fastener for a build-up, reverse lookups, substrate thickness, setting depth, pre-drilling, availability, successors, warranty | CPU |
| Search + writer | Entity pages first (the product's own sheet), BM25 (SQLite FTS5) on the question and on an English rewrite, fused by rank; Apertus-8B writes JSON claims from the top 8 pages | Apertus endpoint |
| Verify | Quote must match the page; every number and code must appear on the cited page; wrong-product, wrong-substrate and wrong-membrane guards; Apertus-70B "supported?" and "relevant?" in one token each; a failed call drops the claim | CPU + Apertus endpoint |
| Render | Translation into the user's language by Apertus-8B, checked again; citations; `KI Konfidenz: Hoch / Mittel / Niedrig` | Apertus endpoint |
| Access | Chat page with live progress steps (FastAPI, server-sent events); batch runner (xlsx, csv, json, xml in; xlsx and json out, with measured timestamps); review page for experts | One Python process |

**Newest document wins, in code.** Every file carries a family, role, language, version and date at ingest. The yearly memos that replace a product or a rule are recorded in a supersession table (old product → successor, with the memo page), which the loader checks against the memo text. Availability and successor questions are answered from that table, and superseded pages are demoted and flagged in search. The language model never decides which document is newer.

**When it refuses.** The router refuses only at a probability of 0.90 or more, and a known product code overrides "off-topic". The assistant asks back when the substrate, the build-up thickness or the product itself is missing ("this screw"). It says "not documented" when no claim survives verification, and it calls a product nonexistent only when its family table is fully validated and the code appears on no page.

**Target architecture.** Our target is (a) on premises: the whole assistant inside SFS's own infrastructure, which is a configuration change, described below. The event setup is (c) a sovereign Swiss cloud for Apertus, which CSCS serves, provided the Kev server also counts `[Kev host location]`. Every component at runtime is open source or has open weights. The runtime needs an OpenAI-compatible Apertus v1.5 endpoint that returns token probabilities, one GPU for the Kev router (optional: without it the 70B router decides), a single SQLite file and a Python process. Today Apertus is served by CSCS through the Keera gateway, Kev runs on a team member's GPU server, and the application runs on a laptop. On premises (architecture a) and air-gapped (architecture b) are a change of two URLs: `LLM_BASE_URL` to a self-hosted vLLM server with the open Apertus weights and `KEV_URL` to a local Kev server; the 8B model and Kev fit on one GPU, the 70B needs several data-centre GPUs or quantisation. We have not yet run a self-hosted deployment. For SFS's own cloud (Microsoft Azure, Databricks desired), ingest becomes a scheduled Databricks job that writes the same tables, Apertus and Kev run on Databricks Model Serving or a vLLM container on Azure, and the FastAPI app runs as a container behind SFS's sign-in. An Azure Swiss region gives data residency, although Azure itself is not a Swiss provider.

**Operation.** A new document release means rerunning ingest (no model needed) and adding new memos to the supersession table. For expert supervision we built a review page (tested, no expert verdicts yet), which runs a list of questions through the live assistant one by one and stores a verdict per answer (correct, partial, wrong, should refuse, should ask, needless refusal), weighted like our evaluation and stamped with the code version. The verdicts, with the reviewer's notes, are meant to feed the next round of fixes.

## 3. Use of Apertus

![Three jobs for Apertus](figures/fig_apertus.png)

Apertus v1.5 does every language task at runtime: Apertus-70B (`swiss-ai/Apertus-v1.5-70B`, gateway `apertus-v1-5-70b`), Apertus-8B (`swiss-ai/Apertus-v1.5-8B`, gateway `apertus-v1-5-8b`) and our Kev adapter on Apertus-8B. We measured both models on the gateway before designing. The 70B decodes at about 10 tokens per second, so a 400-token answer takes about 39 s, while the 8B decodes at about 160. A one-token answer from the 70B, however, costs only the reading of the prompt: 0.17 s at the median. So the 70B never writes; every 70B call returns exactly one token, read from the probabilities (support check, relevance check, fallback router, evaluation judge). The 8B writes the claims, the English search rewrite and the translation, and the model that writes a claim never checks it. All calls run at temperature 0 with hard timeouts per stage.

**Routing first.** We compared five ways to decide whether a question is in scope, on the 231 evaluation questions (55 of them out of scope). Keyword rules alone wrongly refused 44 answerable questions, an 8B tool-call gate 48, and an 8B A/B gate 18. A 70B multiple-choice router that asks twice with the options in reverse order wrongly refused none and caught 33.

**Kev, a fine-tuned Apertus.** To get the 70B router's quality at 8B cost, we trained a decision model with Kev (github.com/jaredpalmer/kev at 0588f85), using the Apertus patch from the Parlamentsthemen project plus our own delimiter fix. Kev adds a rank-16 LoRA adapter and pointer heads to the frozen Apertus-v1.5-8B and returns category, question type and "underspecified" in one call. The first adapter trained for 35 minutes on one A100 (Hugging Face Jobs, about $1.50) on 870 question → label records written in the style of the practice set (no SFS document text, no test questions) plus 2,500 replay records from Kev's public suite, for 2 epochs. On held-out questions it beat the 70B router (category accuracy 0.889 against 0.806, question type 0.826 against 0.652) and tied it on the 231 evaluation questions. The deployed adapter was retrained `[data, epochs]`. In two full runs on the same code, Kev scored +82.0 with 20 false positives and the 70B router +71.5 with 22; the gates' p95 time fell from 1.03 s to 0.55 s. Kev has been the default router since run C31.

| Model (version) | Role | Used at runtime |
|---|---|---|
| Apertus-v1.5-70B | Claim support and relevance checks (one token); fallback router; evaluation judge | Yes |
| Apertus-v1.5-8B | Claim writer, English search rewrite, translation; two scope gates that are logged and decide only if the router fails; the teammate baseline engine selectable in the chat page | Yes |
| Kev: Apertus-v1.5-8B + LoRA r16 + pointer heads | Router (category, question type, vague) | Yes, default |
| Apertus-v1.5-70B-thinking | Optional analysis pass | No (flag off) |
| BAAI/bge-m3 | Dense retrieval | No: measured, −25 points, cut |
| BAAI/bge-reranker-v2-m3 | Reranker | No: built, never measured |
| OCR | None; image-only files are not searchable | No |
| Claude Opus 5.5 (closed) | Coding assistant, synthetic evaluation questions, Kev training labels | No: development only |
| `[other development tools used by teammates]` | Development | No |

## 4. Data and evaluation

**Data.** The 819 SFS event documents (621 PDFs, 144 images, Office files and video transcripts) are licensed for the event only and are not redistributable. Documents, extracted pages, fact tables, the supersession table, evaluation answers and review verdicts live outside the repository, and the configuration refuses to start if the folder for derived data is inside it. The repository holds code, a generic multilingual trade vocabulary and the practice questions that ship with the public challenge template.

**Protocol.** The evaluation set has 231 questions: the 10 training and 10 extra practice questions from SFS, and 211 synthetic questions that Claude Opus 5.5 wrote from document pages; a script reopened every cited page and checked each number and code. About half expect no answer (prices, web shop, wind-load design, other manufacturers' products, products or lengths that do not exist). The 5 SFS test questions were never used for tuning. Each answer is classified as correct answer, correct refusal, correct question back, partial, false positive, needless refusal or needless question, by a deterministic must-have / must-not check plus an Apertus-70B judge for paraphrases. The score weighs a false positive at −3, a correct outcome at +1 and a needless refusal or question at −0.5, so one confident error cancels three right answers. Latency is measured per question against the live gateway.

![Results](figures/fig_results.png)

| Run | Score | False positives | Correct answers | p50 / p95 (s) | What changed |
|---|---|---|---|---|---|
| C4 | +8.0 | 27 | 26 | 0.93 / 3.17 | First full run |
| C13 | +54.0 | 24 | 43 | 0.58 / 2.55 | Availability and warranty from tables |
| C22 | +78.5 | 20 | 50 | 0.56 / 2.78 | Live test loop |
| C30, 70B router / Kev | +71.5 / +82.0 | 22 / 20 | 50 / 52 | 0.45 / 0.36 (p50) | Same code, two routers |
| C32 | +92.5 | 18 | 53 | 0.36 / 1.96 | More fact-table answers |
| **C36** | **+104.5** | **15** | **53** | **0.36 / 1.70** | Fixes for standing errors |

In C36 the 231 questions ended as 53 correct answers, 80 correct refusals, 24 correct questions back, 16 partial answers, 15 false positives, 22 needless refusals, 13 needless questions and 8 cases that refused instead of asking or the reverse. The committed code (`c65d534`) is the C36 snapshot plus two narrower rules, each checked on the item that motivated it.

**Unseen questions.** Because we tuned on the evaluation set over many rounds, we had a separate agent write 200 new questions from document pages only, without seeing our questions (90 answerable, 40 needing a question back, 70 with no documented answer; 90 German, 50 English, 30 French, 30 Italian, with typos and bare article numbers), and ran them once on the committed code. The assistant chose the expected outcome in 145 of 200; median 0.42 s, p95 2.1 s, no errors. We (the team, with Claude Code) read the 20 answers it gave where a refusal or question was expected: 3 are clear false positives (a question with no product named, a product name shared by two variants answered for one of them, and a tool combination implied by two product lists), 1 is off-target, 5 are partial and 11 are correct, mostly because the assistant listed all documented options instead of asking. The larger cost is caution: 23 of the 90 answerable questions were refused. The expected outcomes were written by the generating agent and not checked by a person; the answer texts of the 62 answered questions are not graded yet.

**What we tried.**

| Tried | Measured effect | Kept |
|---|---|---|
| Answers from fact tables instead of the language model | Practice set −4.5 → +4.0 (C1 → C2); table answers 33 → 94 of 231 (C4 → C25) | Yes |
| A harder synthetic evaluation set | Exposed 40 false positives that the 20 practice questions hid | Yes |
| Asking back when the question is vague | Correct questions back 6 → 12 (C5 → C6) | Yes |
| Dense retrieval (bge-m3) | −25 points, +10 false positives: loosely related pages misled the writer | No |
| 8B gates instead of the 70B router | 18 to 48 answerable questions wrongly refused | No |
| Kev router instead of the 70B router | +10.5 points, −2 false positives, gates p95 1.03 → 0.55 s | Yes |
| More free-text answer paths (C10) | +11 answers but +7 false positives | Narrowed |
| A planning loop | Fewer false positives but +15 needless refusals | No |
| Repairing broken writer JSON | More false positives | No |
| Apertus-70B as the writer | About 39 s per answer | No |
| Live test loop: everyday questions every few minutes, fix what is wrong | C12 → C22: +34 → +78.5, false positives 26 → 20 | Yes |
| Commit only if false positives do not rise | Stopped three regressions | Yes |

## 5. Limitations

- The gateway is not deterministic even at temperature 0: on identical code the false-positive count moves by 1 to 2, so part of every single gain is noise.
- The judge misreads some negations, and strict gold answers count some true statements as errors; we did not correct totals by hand.
- Of the 15 remaining false positives, 7 are "this length is not documented" answers that also name the documented range or the nearest lengths, which the scorer counts as offering a product. Whether this pointer, which SFS experts also give, helps or hurts is open.
- The assistant is cautious: about one in four answerable new questions was refused.
- Newest-wins demotes superseded pages but does not delete them, and each new memo must be added to the supersession table.
- On a degraded gateway, p95 rose to 15.8 s (run C35). Without the Kev GPU the slower 70B router decides.
- No OCR, no image input and no multi-turn chat yet; image-only documents are not searchable.
- One model generated the synthetic questions from the same documents, and only 20 real SFS questions were available.

## 6. Reproducibility

- **Hardware:** a laptop with Python 3.12 and `uv`, access to an Apertus v1.5 endpoint, and optionally one GPU for Kev (`SFS_FLAG_KEV_ROUTER=0` switches it off).
- **Setup:** copy `.env.example` to `.env`, set `LLM_NAME`, `LLM_BASE_URL`, `LLM_API_KEY` and `SFS_DATA_DIR` (outside the repository), then build the database once: `uv run python -m src.sfs_assistant.ingest.build_pages`, `...ingest.tables`, `...ingest.load_supersession`, `...ingest.aliases`, `...ingest.visual`.
- **Run:** chat `uv run uvicorn src.sfs_assistant.server:app --port 8000`; review page `uv run uvicorn src.sfs_assistant.review:app --port 8010` (`/review`); batch `uv run python -m src.sfs_assistant.batch QUESTIONS.xlsx --warmup`; evaluation `uv run python -m src.sfs_assistant.eval.run --sets train,extra,synth --judge --tag NAME`.
- **Timestamps are measured.** The batch runner records `started_at`, `finished_at` and `duration_s` around the full pipeline call for each question, also for failed ones, refuses to run with the response cache on, and reports the untimed warm-up call separately. A dry run of 10 questions took 11.5 s in total (median 0.8 s, slowest 2.7 s).
- **Not in the repository:** the SFS documents, the curated supersession table, the synthetic questions and the Kev adapter `[adapter location]`.
- **Run history:** every evaluation run, its commit and its flags are in `docs/eval-history.md`; code as of commit `[final commit]`.

## License

Text under Creative Commons Attribution 4.0 (CC BY 4.0) and code under Apache-2.0. Apertus v1.5 is released under Apache-2.0 with an acceptable use policy. The SFS documents are not part of this repository and are not licensed for redistribution.

## References

1. Project Apertus (ETH Zurich, EPFL, CSCS), Apertus v1.5: https://huggingface.co/swiss-ai/Apertus-v1.5-8B, https://huggingface.co/swiss-ai/Apertus-v1.5-70B
2. Kev decision models: https://github.com/jaredpalmer/kev
3. Apertus patch for Kev from the Parlamentsthemen project: https://github.com/prakash-aryan/parlamentsthemen
4. SQLite FTS5, PyMuPDF, FastAPI; BAAI bge-m3 and bge-reranker-v2-m3 (evaluated, not used at runtime)
5. This repository: `docs/eval-history.md`, `docs/experiments.md`, `docs/decisions.md`, `docs/pipeline-full.md`
