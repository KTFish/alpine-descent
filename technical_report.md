# Technical report: SFS flat-roof fastening assistant

Trusted answers from SFS product documents with Apertus, for SFS construction engineers.

- **Code:** `[public repo URL]`
- **Team:** Alpine Descent (Ghassen Zaara, Jan Karaś, Ahlem Trabelsi, Amine Cheikhrouhou, Jacob Behrendt)
- **Challenge:** SFS, Product Knowledge Assistant: trusted answers from technical product documentation
- **Event:** Hack Apertus, Basel, 4 and 5 December 2026
- **Demo:** `[demo video link]` (≤ 2 min)

## 1. Summary

An SFS construction engineer knows fastening systems, but cannot memorize every specification across 819 unstructured SFS documents (product sheets, catalogues, yearly technical memos, approvals) in German, English, French or Italian. When they look up whether a fastener works on wood, a wrong answer is expensive because a fastener in the wrong substrate can fail in a storm. SFS therefore asked for an assistant that cites document and page for every statement, says "not documented" instead of guessing, asks back when a key input is missing, and follows the newest document when two disagree.

We started from a plain search-and-write baseline and improved it in nine measured steps (Section 2). The final pipeline (engine `alpine`, commit `ad40700`) joins our gates and table answers with a teammate's document reading and search. It takes product data **from checked tables, not from a language model**, and lets **Apertus** decide, write and check everything else. A router we fine-tuned on Apertus-8B decides in about 0.1 s whether to answer, ask back or refuse, Apertus-8B writes short statements with verbatim quotes, and Apertus-70B checks every statement against the cited page with a one-token yes or no.

| | First full run (C4) | Final pipeline (`ad40700`) |
|---|---|---|
| Score on 231 questions (false positive −3, correct +1, needless refusal −0.5) | +8.0 | **+154.0** |
| False positives (confident answers the documents do not support) | 27 | **7** |
| Median / p95 answer time | 0.93 s / 3.17 s | **0.36 s / 2.2 s** |

On a teammate's 34 product questions it was right 34 times with no false positive; on a second teammate's 108-case benchmark it chose the expected outcome in 77 (Section 5).

How three answers look to the user (product codes replaced by placeholders):

```
Für CL 150 mm auf Beton: Tülle XX-50×120 mit Befestiger YY-6,3×130 (Art.-Nr. 1234567, VPE 500)
(Flachdach-Katalog 2025, S. 1xx).
KI Konfidenz: Hoch

What is the build-up thickness (clamping length CL in mm)? Then I can select the exact sleeve and fastener length.

Je n'ai trouvé aucune information fiable à ce sujet dans la documentation SFS.
Veuillez contacter le support technique SFS.
Confiance IA: Faible
```

## 2. From baseline to final

We measured every step on the same questions: the 20 SFS practice questions plus 211 harder synthetic ones (Section 5). About half of them should get no answer, and one confident error costs as much as three right answers, so a change only stayed if it did not add false positives.

![From baseline to final](figures/fig_journey.png)

**0. Baseline: search, write, check.** Keyword search over all pages, Apertus-8B writes the answer from the top pages, and a verifier checks it. On the 20 practice questions it scored −4.5 because it could not resolve product codes and refused 11 answerable questions.

**1. Product data from tables.** We parsed product ranges, catalogue articles, the sleeve-and-fastener selection tables and more into ten SQLite tables with validators (article numbers unique and cross-checked against the catalogue, lengths matching the code). The pipeline now answers lookups by copying a checked row into a fixed template. Practice score rose from −4.5 to +4.0.

**2. A harder test.** Twenty questions were too few to trust. We added 211 synthetic questions written from document pages, with traps such as lengths that do not exist. They exposed 40 false positives the practice set had hidden, and the first full run on all 231 questions scored **+8 with 27 false positives**. This became our real baseline.

**3. Decide before answering.** A router now decides first whether to answer, ask back or refuse. Of five designs, keyword rules wrongly refused 44 answerable questions and 8B gates refused 18 to 48, while an Apertus-70B multiple-choice router refused none and caught 33 of 55 out-of-scope questions. Vague questions ("this screw", no roof build-up given) now get a question back; correct questions back doubled and the score rose to +17.

**4. Check every claim, fail closed.** A claim must quote the cited page, every number and code in it must appear on that page, and Apertus-70B must answer "supported". If a check fails or times out, the verifier drops the claim. Apertus-8B translates surviving claims into the user's language and the verifier checks them again. Score +19.5.

**5. More answers from tables, and a live test loop.** Availability, successors and warranty periods now come from tables, and a curated supersession table implements "newest document wins" in code. In a live test loop we fed everyday questions to the assistant every few minutes and fixed what went wrong. Score **+54 with 24 false positives**.

**6. Widen the deterministic paths.** Each loop round moved another family of questions from free-text answers to table answers, for example tools and accessories. Table answers grew from 33 to 94 of the 231 questions, each one replacing a free text that could get a digit wrong. Score **+78.5 with 20 false positives**.

**7. Kev, our fine-tuned Apertus router.** Three 70B router calls per question were the slowest part of the gates. We trained a decision model on Apertus-8B with a LoRA adapter (Section 4). On the same code it beat the 70B router, +82.0 with 20 false positives against +71.5 with 22, and halved the gates' p95 time. It has been the default since run C31 (**+86**).

**8. Fix the standing errors one by one.** We read every remaining false positive, grouped them by cause and fixed each cause in code with a regression test. The assistant asks which product when the question only says "this", asks for the build-up when one length is requested, and answers "not documented" for lengths that do not exist. We re-run a snapshot of 677 earlier test prompts after each change to catch side effects. The score reached **+104.5 with 15 false positives**, median 0.36 s.

**9. Team merge.** Four team members had built separate pipelines. We kept our front end (gates, table answers, checks) and added a teammate's retrieval as a second search list, using his document reading with OCR and table-row chunks, keyword plus dense search, and a reranker. We also fixed the errors a second teammate's 108-case benchmark exposed. One fix parses "RP75 Tülle in 380" as the length RP75×380, which removed a real trap false positive. Our pipeline alone scored +154.5 with 6 false positives and 63 correct answers; with the teammate's retrieval it scores **+154.0 with 7 false positives and 65 correct answers**. Finally we switched the keyword rules off (Section 3), and the score stayed identical.

**What did not work.**

| Tried | Measured effect | Decision |
|---|---|---|
| Dense retrieval (bge-m3) on our own page index | −25 points and +10 false positives because loosely related pages misled the writer | Removed; dense search now runs only inside the teammate's reranked list |
| Keyword rules for price, shop and wind load | Same score without them (+154.0, 7 false positives); 77/56 vs 77/55 on the 108-case benchmark | Off (`keyword_rules=False`); Kev decides |
| Teammate's full pipeline on our questions | Answers more on his benchmark, but 81 false positives on our 231 | Only his retrieval, behind our gates |
| Opening more free-text answer paths | +11 answers, +7 false positives | Narrowed again |
| A planning loop | Fewer false positives, +15 needless refusals | Not merged |
| Repairing broken writer JSON | More false positives | Off |
| Apertus-70B as the writer | About 39 s per answer | 70B only checks |

## 3. Final architecture

![How the assistant answers a question](figures/fig_system.png)

| Component | What it does | Runs on |
|---|---|---|
| Ingest | Ours: page text with a header (document, version, page); validated fact tables; supersession table. Teammate's: all 819 files accounted for, 588 read with Docling + OCR into row chunks, 147 skipped on purpose (memo attachments such as the 2017 catalogue and old approvals, declarations in other languages, videos without speech, disclaimer, duplicate DOCX) | Once per document release; GPU for OCR and embeddings |
| Normalise | Language, product codes, material numbers, slots (substrate, build-up thickness CL, system), question type | CPU |
| Gates (in parallel) | SQL premise check: does the code, length or variant exist, was it replaced; Kev router: category (technical, commercial, calculation, third-party, off-topic), question type, vague or not, and the category alone decides price, shop, wind-load and third-party refusals; two Apertus-8B scope checks (tool call, A/B token probability). Keyword rules off | CPU + one GPU for Kev |
| Paths | Premise traps return "not documented" with the documented range and nearest lengths. Missing or vague substrate, build-up or product triggers a question back. About 25 SQL templates answer sleeve and fastener by CL, material number, lengths, packaging, setting depth, pre-drilling and hardboard, returning "not documented" if a condition is missing from the table. Availability, successor and warranty come from tables; everything else goes to search | CPU |
| Search | Our lists (product pages, keyword search on the question and an Apertus-8B English rewrite, approval and warranty documents when asked) and the teammate's list (keyword, bge-m3 dense and bge-reranker) fused by rank with his list at weight 2.0. Newest version wins; keeps top 8. If his service is down, our lists search alone and retry after 60 s | CPU + GPU node |
| Write + verify | Apertus-8B writes statements as JSON (text, source, quote). Each needs its quote and every number and code on the page plus an Apertus-70B "supported"; the pipeline drops failing statements and returns "not documented" with a support pointer if none survive. Membrane, substrate and brand guards run here | Apertus endpoint |
| Render | Translation by Apertus-8B, (document, page) citations, `KI Konfidenz: Hoch / Mittel / Niedrig` | Apertus endpoint |
| Access | Chat page with live progress steps; batch runner with measured timestamps; review page for experts | One Python process |

**Newest document wins, in code.** Every file carries a family, role, version and date. We record yearly memos that replace a product or rule in a supersession table and check them against the memo text at load time. The pipeline answers availability and successor questions from that table, and search demotes and flags superseded pages. The language model never decides which document is newer.

**When it refuses.** Kev's category decides out-of-scope refusals; if Kev is unreachable, the Apertus-70B router takes over. A known product code overrides "off-topic". The assistant says "not documented" when no statement survives verification, and it calls a product nonexistent only if its family table is validated and the code appears on no page.

**Deployment and target.** At the event the whole pipeline runs on one rented GPU node (DataCrunch, RTX PRO 6000, 96 GB) next to the teammate's index, Kev, the embedder and the reranker, all bound to 127.0.0.1; an SSH tunnel exposes the chat page. Apertus 70B and 8B come from CSCS through the Keera gateway (OpenAI-compatible); every other model has open weights. Our target is (a) on-premises deployment, running the whole assistant inside SFS's own infrastructure. The runtime needs an OpenAI-compatible Apertus v1.5 endpoint that returns token probabilities, one GPU for Kev, the embedder and the reranker, one SQLite file, the search index and a Python process. The GPU is optional; without it, the 70B router decides and our lists search alone. Moving on premises or air-gapped (b) changes the endpoint URLs, pointing `LLM_BASE_URL` to a self-hosted vLLM server with the open weights. The 8B and Kev fit on one GPU; the 70B needs several data-centre GPUs or quantisation. We have not yet run Apertus self-hosted. In SFS's Azure environment, ingest becomes a scheduled Databricks job, Apertus and Kev run on Databricks Model Serving or a vLLM container, and the app runs as a container behind SFS's sign-in.

**Operation.** A new document release means rerunning ingest and adding new memos to the supersession table. For expert supervision we built a review page (tested, no expert verdicts yet). It runs a list of questions through the live assistant one by one, an expert picks a verdict per answer (correct, partial, wrong, should refuse, should ask, needless refusal), and the review page scores the verdicts like our evaluation and stamps them with the code version.

## 4. Use of Apertus

![Three jobs for Apertus](figures/fig_apertus.png)

Apertus v1.5 does every language task at runtime. We measured both models on the gateway before designing. The 70B writes at about 10 tokens per second (a 400-token answer takes about 39 s) and the 8B at about 160, but a one-token answer from the 70B costs only reading the prompt, 0.17 s at the median. So the 70B never writes. Each 70B call returns one token, read from the probabilities. The 8B writes the statements, the English search rewrite and the translation. All calls run at temperature 0 with hard timeouts per stage.

**Kev.** We trained a decision model with Kev (github.com/jaredpalmer/kev at 0588f85), using the Apertus patch from the Parlamentsthemen project plus our own fix. It adds a rank-16 LoRA adapter and pointer heads to the frozen Apertus-v1.5-8B and returns category, question type and "underspecified" in one call (about 0.1 s on the GPU node). The first adapter trained for 35 minutes on one A100 (Hugging Face Jobs, about $1.50) for 2 epochs. Its training data was 870 labeled questions in the style of the practice set (no SFS document text, no test questions) plus 2,500 replay records from Kev's public suite. On held-out questions it beat the 70B router (category accuracy 0.889 against 0.806, question type 0.826 against 0.652). The deployed adapter (`aminechr54/sfs-kev-apertus8b` on Hugging Face) was retrained `[data, epochs]`.

| Model (version) | Role | At runtime |
|---|---|---|
| Apertus-v1.5-70B (`apertus-v1-5-70b`) | Support checks (one token); fallback router; evaluation judge | Yes |
| Apertus-v1.5-8B (`apertus-v1-5-8b`) | Statement writer, English search rewrite, translation; two scope checks | Yes |
| Kev: Apertus-v1.5-8B + LoRA r16 + pointer heads (`aminechr54/sfs-kev-apertus8b`) | Router | Yes, self-hosted on the GPU node |
| BAAI/bge-m3 | Dense embeddings in the teammate's search list | Yes |
| BAAI/bge-reranker-v2-m3 | Reranks the teammate's search list | Yes |
| Docling with RapidOCR | Reads documents and scanned pages into text and table rows | Ingest only |
| PP-OCRv4 detection + recognition, PP-OCR mobile v2.0 angle classifier (PaddleOCR, Apache-2.0; ONNX via RapidOCR 1.4.4, CPU) | Chat only: reads a photographed box label; the pipeline accepts the product only if an article number or code matches the fact tables | Yes, chat only (not in batch) |
| Claude Opus 5.5 (closed); `[other development tools]` | Coding assistant, synthetic questions, Kev training labels | No: development only |

## 5. Evaluation

**Questions.** Our 231 questions consist of the 10 training and 10 extra practice questions from SFS, plus 211 synthetic questions that Claude Opus 5.5 wrote from document pages (a script reopened every cited page and checked each number and code). About half expect no answer: prices, web shop, wind-load design, other manufacturers, products or lengths that do not exist. We never used the 5 SFS test questions for tuning. We also ran two teammates' sets with their own labels: 108 benchmark cases with a scorer, and 34 product questions.

**Scoring.** A deterministic must-have and must-not check, plus an Apertus-70B judge for paraphrases, classifies each answer. A false positive scores −3, a correct answer, refusal or question back +1, and a needless refusal or question −0.5. We measure latency per question against the live gateway.

**Results of the final pipeline.**

| Set | Final pipeline | Comparison |
|---|---|---|
| Our 231 (score, false positives, correct answers) | **+154.0, 7, 65**; median 0.36 s, p95 2.2 s | Ours before the teammate's search +154.5, 6, 63. Other team pipelines: teammate 70B −125.0 (81 false positives), teammate 8B −83.0 (67 false positives), Clef −131.5 (75 false positives), tool-call gate −213.5 (95 false positives) |
| 108-case benchmark (outcome / core / strict) | **77 / 56 / 33** | Teammate 70B 91 / 67 / 41; ours before the fixes 77 / 54 / 31 |
| 34 product questions | **34 / 34** (27 answers, 7 correct refusals), 0 false positives | |
| Retrieval only: gold page at rank 1 (87 gold pages) | | Teammate's search 63 / 87; ours 29 / 87 |

**What the numbers show.** The teammate's search finds the right page more than twice as often, and inside our pipeline it adds 4 correct answers on the 231 (65 against 63 net) at the cost of about one false positive (an approval page-count nuance). His full pipeline answers more of the 108 benchmark cases, but on SFS-expert-style questions (traps, prices, questions that need a question back) it produces many false positives; that is why his search sits behind our gates. Switching off the keyword rules changed nothing on the 231 and one core case on the 108.

**Caveats.** The 231 are partly synthetic and we developed the pipeline against them. We compared the settings (search weight, rules off) on the same sets they are reported on, one run each; differences of 1 or 2 items are within run-to-run noise. An earlier version (`c65d534`) chose the expected outcome on 145 of 200 unseen questions written by a separate agent; we have not rerun that set on the final pipeline.

## 6. Limitations

- The gateway is not deterministic even at temperature 0, so the false-positive count moves by 1 to 2 between identical runs.
- Some remaining false positives are "this length is not documented" answers that also name the documented range or nearest lengths, which the scorer reads as offering a product. SFS experts give the same pointer; whether it helps is open.
- The assistant is cautious; on the earlier unseen set, it refused about one in four answerable questions.
- Each new memo must go into the supersession table; search demotes superseded pages rather than deleting them.
- The pipeline depends on the GPU node for Kev and the teammate's search; without them the 70B router decides and our lists search alone, which is slower and finds the right page less often.
- The chat reads box labels (OCR) and handles short follow-ups ("und auf Beton?") by rewriting them into one visible full question. It does not keep a longer conversation history, and batch mode has neither. We tested label OCR on synthetic labels only. The synthetic questions come from one model, and only 20 real SFS questions were available.

## 7. Reproducibility

- **Needs.** Python 3.12 and `uv`, an Apertus v1.5 endpoint, and optionally one GPU for Kev, the embedder and the reranker (`SFS_FLAG_KEV_ROUTER=0` switches Kev off).
- **Setup.** Copy `.env.example` to `.env` and set `LLM_NAME`, `LLM_BASE_URL`, `LLM_API_KEY` and `SFS_DATA_DIR` (outside the repository). Build the database once with `uv run python -m src.sfs_assistant.ingest.build_pages`, then `ingest.tables`, `ingest.load_supersession`, `ingest.aliases` and `ingest.visual`. Build the teammate's index with the code in `src/ingest` and `src/common`.
- **Run.** Chat: `uv run uvicorn src.sfs_assistant.server:app --port 8000`. Review page: `uv run uvicorn src.sfs_assistant.review:app --port 8010`. Batch: `uv run python -m src.sfs_assistant.batch QUESTIONS.xlsx --warmup`. Evaluation: `uv run python -m src.sfs_assistant.eval.run --sets train,extra,synth --judge --tag NAME`.
- **Timestamps are measured.** The batch runner records `started_at`, `finished_at` and `duration_s` around the full pipeline call for every question, including failed ones, refuses to run with the response cache on, and reports the warm-up call separately. A dry run of 10 questions took 11.5 s (median 0.8 s, slowest 2.7 s).
- **Not in the repository.** The SFS documents and everything derived from them (including the search index) and the synthetic questions. The Kev adapter is on Hugging Face (`aminechr54/sfs-kev-apertus8b`). Every evaluation run with its commit and flags is in `docs/eval-history.md`; the final pipeline is engine `alpine`, branch `feat/core-pipeline`, commit `ad40700`.

## License

Text under CC BY 4.0, code under Apache-2.0. Apertus v1.5 is released under Apache-2.0 with an acceptable use policy. The SFS documents are not part of this repository.

## References

1. Project Apertus (ETH Zurich, EPFL, CSCS), Apertus v1.5: https://huggingface.co/swiss-ai/Apertus-v1.5-8B, https://huggingface.co/swiss-ai/Apertus-v1.5-70B
2. Kev decision models: https://github.com/jaredpalmer/kev; Apertus patch from Parlamentsthemen: https://github.com/prakash-aryan/parlamentsthemen
3. SQLite FTS5, PyMuPDF, FastAPI, Docling, RapidOCR, BAAI bge-m3 and bge-reranker-v2-m3, rough.js (figures)
