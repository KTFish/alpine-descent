# Technical report: SFS flat-roof fastening assistant

Trusted answers from SFS product documents with Apertus, for the person on the roof.

- **Code:** `[public repo URL]`
- **Team:** Alpine Descent (Ghassen Zaara, Jan Karaś, Ahlem Trabelsi, Amine Cheikhrouhou, Jacob Behrendt)
- **Challenge:** SFS, Product Knowledge Assistant: trusted answers from technical product documentation
- **Event:** Hack Apertus, Basel, 4 and 5 December 2026
- **Demo:** `[demo video link]` (≤ 2 min)

## 1. Summary

A roofer on a flat roof holds a box of fasteners, types the product code into a phone and asks: "can I use this on wood?". The answer is somewhere in 819 SFS documents (product sheets, catalogues, yearly technical memos, approvals) in German, English, French or Italian. A wrong answer is expensive, because a fastener in the wrong substrate can fail in a storm. SFS therefore asked for an assistant that cites document and page for every statement, says "not documented" instead of guessing, asks back when a key input is missing, and follows the newest document when two disagree.

We started from a plain search-and-write baseline and improved it in eight measured steps (Section 2). The final assistant takes product data **from checked tables, not from a language model**, and lets **Apertus** decide, write and check everything else: a router we fine-tuned on Apertus-8B decides in about 0.2 s whether to answer, ask back or refuse; Apertus-8B writes short claims with verbatim quotes; and Apertus-70B checks every claim against the cited page with a one-token yes or no.

| | First full run (C4) | Final (C36) |
|---|---|---|
| Score on 231 questions (false positive −3, correct +1, needless refusal −0.5) | +8.0 | **+104.5** |
| False positives (confident answers the documents do not support) | 27 | **15** |
| Median / p95 answer time | 0.93 s / 3.17 s | **0.36 s / 1.70 s** |

On 200 new questions that no one had tuned on, the assistant chose the expected outcome (answer, ask back or no answer) in 145 cases (Section 5).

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

**0. Baseline: search, write, check.** Keyword search over all pages, Apertus-8B writes the answer from the top pages, and a verifier checks it. On the 20 practice questions it scored −4.5: it could not resolve product codes, so it refused 11 answerable questions.

**1. Product data from tables.** We parsed product ranges, catalogue articles, the sleeve-and-fastener selection tables and more into ten SQLite tables with validators (article numbers unique and cross-checked against the catalogue, lengths matching the code). Lookups are now answered by copying a checked row into a fixed template. Practice score: −4.5 → +4.0.

**2. A harder test.** Twenty questions were too few to trust. We added 211 synthetic questions written from document pages, with traps such as lengths that do not exist. They exposed 40 false positives the practice set had hidden, and the first full run on all 231 questions scored **+8 with 27 false positives**. This became our real starting line.

**3. Decide before answering.** A router now decides first: answer, ask back or refuse. Of five designs, keyword rules wrongly refused 44 answerable questions and 8B gates 18 to 48, while an Apertus-70B multiple-choice router refused none and caught 33 of 55 out-of-scope questions. Vague questions ("this screw", no roof build-up given) now get a question back; correct questions back doubled and the score rose to +17.

**4. Check every claim, fail closed.** A claim must quote the cited page, every number and code in it must appear on that page, and Apertus-70B must answer "supported". If a check fails or times out, the claim is dropped. Claims are translated into the user's language and checked again. Score +19.5.

**5. More answers from tables, and a live test loop.** Availability, successors and warranty periods now come from tables, and a curated supersession table implements "newest document wins" in code. In a live test loop we fed everyday questions to the assistant every few minutes and fixed what went wrong. Score **+54 with 24 false positives**.

**6. Widen the deterministic paths.** Each loop round moved another family of questions from free-text answers to table answers, for example tools and accessories. Table answers grew from 33 to 94 of the 231 questions, each one replacing a free text that could get a digit wrong. Score **+78.5 with 20 false positives**.

**7. Kev, our fine-tuned Apertus router.** Three 70B router calls per question were the slowest part of the gates. We trained a decision model on Apertus-8B with a LoRA adapter (Section 4). On the same code it beat the 70B router, +82.0 with 20 false positives against +71.5 with 22, and halved the gates' p95 time. It has been the default since run C31: **+86**.

**8. Fix the standing errors one by one.** We read every remaining false positive, grouped them by cause and fixed each cause in code with a regression test: ask which product when the question only says "this", ask for the build-up when one length is requested, answer "not documented" for lengths that do not exist. A snapshot of 677 earlier test prompts is re-run after each change to catch side effects. Final: **+104.5 with 15 false positives**, median 0.36 s.

**What did not work.**

| Tried | Measured effect | Decision |
|---|---|---|
| Dense retrieval (bge-m3) | −25 points, +10 false positives: loosely related pages misled the writer | Removed |
| Opening more free-text answer paths | +11 answers, +7 false positives | Narrowed again |
| A planning loop | Fewer false positives, +15 needless refusals | Not merged |
| Repairing broken writer JSON | More false positives | Off |
| Apertus-70B as the writer | About 39 s per answer | 70B only checks |

## 3. Final architecture

![How the assistant answers a question](figures/fig_system.png)

| Component | What it does | Runs on |
|---|---|---|
| Ingest | Page text with a header (document, version, page); validated fact tables; supersession table | Once per document release, CPU, no model |
| Gates | Keyword rules (price, EAN, wind-load design); SQL check that product and length exist; Kev router; slot rules for missing inputs | CPU + one GPU for Kev |
| Table answers | Fixed templates in four languages: lengths, packaging, sleeve + fastener per build-up, substrate rules, availability, warranty | CPU |
| Search + writer | The product's own sheet first, keyword search on the question and an English rewrite, fused by rank; Apertus-8B writes claims from the top 8 pages | Apertus endpoint |
| Verify | Quote and numbers on the cited page; product, substrate and membrane guards; Apertus-70B support and relevance checks | CPU + Apertus endpoint |
| Render | Translation, citations, `KI Konfidenz: Hoch / Mittel / Niedrig` | Apertus endpoint |
| Access | Chat page with live progress steps; batch runner with measured timestamps; review page for experts | One Python process |

**Newest document wins, in code.** Every file carries a family, role, version and date. Yearly memos that replace a product or rule are recorded in a supersession table, checked against the memo text at load time. Availability and successor questions are answered from it, and superseded pages are demoted and flagged in search. The language model never decides which document is newer.

**When it refuses.** The router refuses only at a probability of 0.90 or more, and a known product code overrides "off-topic". The assistant says "not documented" when no claim survives verification, and it calls a product nonexistent only if its family table is fully validated and the code appears on no page.

**Target architecture.** Our target is (a) on premises: the whole assistant inside SFS's own infrastructure. Every runtime component is open source or has open weights, and the runtime needs only an OpenAI-compatible Apertus v1.5 endpoint that returns token probabilities, one GPU for Kev (optional; without it the 70B router decides), one SQLite file and a Python process. The event setup is (c) a sovereign Swiss cloud: CSCS serves Apertus through the Keera gateway, and Kev runs on a team member's GPU server `[Kev host location]`. Moving on premises or air-gapped (b) changes two URLs: `LLM_BASE_URL` to a self-hosted vLLM server with the open weights and `KEV_URL` to a local Kev. The 8B and Kev fit on one GPU; the 70B needs several data-centre GPUs or quantisation. We have not yet run a self-hosted deployment. In SFS's Azure environment, ingest becomes a scheduled Databricks job, Apertus and Kev run on Databricks Model Serving or a vLLM container, and the app runs as a container behind SFS's sign-in.

**Operation.** A new document release means rerunning ingest and adding new memos to the supersession table. For expert supervision we built a review page (tested, no expert verdicts yet): it runs a list of questions through the live assistant one by one, an expert picks a verdict per answer (correct, partial, wrong, should refuse, should ask, needless refusal), and the verdicts are scored like our evaluation and stamped with the code version.

## 4. Use of Apertus

![Three jobs for Apertus](figures/fig_apertus.png)

Apertus v1.5 does every language task at runtime. We measured both models on the gateway before designing: the 70B writes at about 10 tokens per second (a 400-token answer takes about 39 s) and the 8B at about 160, but a one-token answer from the 70B costs only reading the prompt, 0.17 s at the median. So the 70B never writes: each 70B call returns one token, read from the probabilities. The 8B writes the claims, the English search rewrite and the translation. All calls run at temperature 0 with hard timeouts per stage.

**Kev.** We trained a decision model with Kev (github.com/jaredpalmer/kev at 0588f85), using the Apertus patch from the Parlamentsthemen project plus our own fix. It adds a rank-16 LoRA adapter and pointer heads to the frozen Apertus-v1.5-8B and returns category, question type and "underspecified" in one call. The first adapter trained for 35 minutes on one A100 (Hugging Face Jobs, about $1.50) on 870 question → label records in the style of the practice set (no SFS document text, no test questions) plus 2,500 replay records from Kev's public suite, for 2 epochs. On held-out questions it beat the 70B router (category accuracy 0.889 against 0.806, question type 0.826 against 0.652). The deployed adapter was retrained `[data, epochs]`.

| Model (version) | Role | At runtime |
|---|---|---|
| Apertus-v1.5-70B (`apertus-v1-5-70b`) | Support and relevance checks (one token); fallback router; evaluation judge | Yes |
| Apertus-v1.5-8B (`apertus-v1-5-8b`) | Claim writer, search rewrite, translation; two logged scope gates that decide only if the router fails; teammate baseline engine in the chat page | Yes |
| Kev: Apertus-v1.5-8B + LoRA r16 + pointer heads | Router | Yes, default |
| PP-OCRv4 detection + recognition, PP-OCR mobile v2.0 angle classifier (PaddleOCR, Apache-2.0; ONNX via RapidOCR 1.4.4, CPU) | Chat only: reads a photographed box label; the product is accepted only if an article number or code matches the fact tables | Yes, chat only (not in batch) |
| BAAI/bge-m3, bge-reranker-v2-m3 | Dense retrieval, reranking | No: cut or never measured |
| Claude Opus 5.5 (closed); `[other development tools]` | Coding assistant, synthetic questions, Kev training labels | No: development only |

## 5. Evaluation

**Questions.** 231 in total: the 10 training and 10 extra practice questions from SFS, and 211 synthetic questions that Claude Opus 5.5 wrote from document pages (a script reopened every cited page and checked each number and code). About half expect no answer: prices, web shop, wind-load design, other manufacturers, products or lengths that do not exist. The 5 SFS test questions were never used for tuning.

**Scoring.** Each answer is classified by a deterministic must-have / must-not check plus an Apertus-70B judge for paraphrases. A false positive scores −3, a correct answer, refusal or question back +1, and a needless refusal or question −0.5. Latency is measured per question against the live gateway.

**Final run (C36).** 53 correct answers, 80 correct refusals, 24 correct questions back, 16 partial answers, 15 false positives, 22 needless refusals, 13 needless questions, and 8 that refused instead of asking or the reverse. 224 of 231 answers took under 2 s. The committed code (`c65d534`) is this snapshot plus two narrower rules.

**Unseen questions.** Because we tuned on the evaluation set over many rounds, a separate agent wrote 200 new questions from document pages without seeing ours (90 answerable, 40 needing a question back, 70 without a documented answer; in German, English, French and Italian, with typos and bare article numbers). We ran them once on the committed code:

- The assistant chose the expected outcome in **145 of 200**; median 0.42 s, p95 2.1 s, no errors.
- It answered 20 questions where a refusal or question was expected. We (the team, with Claude Code) read them: 3 are clear false positives (no product named; a name shared by two variants answered for one; a tool combination implied by two product lists), 1 is off-target, 5 are partial and 11 correct, mostly listing all documented options instead of asking.
- The main cost is caution: 23 of the 90 answerable questions were refused.
- The expected outcomes come from the generating agent and were not checked by a person; the 62 answers to answerable questions are not graded yet.

## 6. Limitations

- The gateway is not deterministic even at temperature 0: the false-positive count moves by 1 to 2 between identical runs.
- Of the 15 remaining false positives, 7 are "this length is not documented" answers that also name the documented range or nearest lengths, which the scorer reads as offering a product. SFS experts give the same pointer; whether it helps is open.
- The assistant is cautious: about one in four answerable new questions was refused.
- Each new memo must be added to the supersession table; superseded pages are demoted, not deleted.
- On a degraded gateway p95 rose to 15.8 s (run C35); without the Kev GPU the slower 70B router decides.
- The chat reads box labels (OCR) and handles short follow-ups ("und auf Beton?") by rewriting them into one visible full question; it does not keep a longer conversation history, and batch mode has neither. Label OCR was tested on synthetic labels only. The synthetic questions come from one model, and only 20 real SFS questions were available.

## 7. Reproducibility

- **Needs:** Python 3.12 and `uv`, an Apertus v1.5 endpoint, optionally one GPU for Kev (`SFS_FLAG_KEV_ROUTER=0` switches it off).
- **Setup:** copy `.env.example` to `.env`, set `LLM_NAME`, `LLM_BASE_URL`, `LLM_API_KEY` and `SFS_DATA_DIR` (outside the repository), then build the database once with `uv run python -m src.sfs_assistant.ingest.build_pages`, then `ingest.tables`, `ingest.load_supersession`, `ingest.aliases` and `ingest.visual`.
- **Run:** chat `uv run uvicorn src.sfs_assistant.server:app --port 8000`; review page `uv run uvicorn src.sfs_assistant.review:app --port 8010`; batch `uv run python -m src.sfs_assistant.batch QUESTIONS.xlsx --warmup`; evaluation `uv run python -m src.sfs_assistant.eval.run --sets train,extra,synth --judge --tag NAME`.
- **Timestamps are measured.** The batch runner records `started_at`, `finished_at` and `duration_s` around the full pipeline call for every question, including failed ones, refuses to run with the response cache on, and reports the warm-up call separately. A dry run of 10 questions took 11.5 s (median 0.8 s, slowest 2.7 s).
- **Not in the repository:** the SFS documents and everything derived from them, the synthetic questions and the Kev adapter `[adapter location]`. Every evaluation run with its commit and flags is in `docs/eval-history.md`; code as of commit `[final commit]`.

## License

Text under CC BY 4.0, code under Apache-2.0. Apertus v1.5 is released under Apache-2.0 with an acceptable use policy. The SFS documents are not part of this repository.

## References

1. Project Apertus (ETH Zurich, EPFL, CSCS), Apertus v1.5: https://huggingface.co/swiss-ai/Apertus-v1.5-8B, https://huggingface.co/swiss-ai/Apertus-v1.5-70B
2. Kev decision models: https://github.com/jaredpalmer/kev; Apertus patch from Parlamentsthemen: https://github.com/prakash-aryan/parlamentsthemen
3. SQLite FTS5, PyMuPDF, FastAPI, rough.js (figures)
