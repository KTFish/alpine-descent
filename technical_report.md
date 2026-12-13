# Technical report: SFS flat-roof fastening assistant

Trusted answers from SFS product documents with Apertus, for the person on the roof.

- **Code:** https://github.com/KTFish/alpine-descent
- **Team:** Alpine Descent (Ghassen Zaara, Jan Karaś, Ahlem Trabelsi, Amine Cheikhrouhou, Jacob Behrendt)
- **Challenge:** SFS, Product Knowledge Assistant: trusted answers from technical product documentation
- **Event:** Hack Apertus, Basel, 4 and 5 December 2026
- **Demo:** `[demo video link]` (≤ 2 min)

## 1. Summary

A roofer on a flat roof holds a box of fasteners, types the product code into a phone and asks: "can I use this on wood?". The answer is somewhere in 819 SFS documents (product sheets, catalogues, yearly technical memos, approvals) in German, English, French or Italian. A fastener in the wrong substrate can fail in a storm, so SFS asked for an assistant that cites document and page for every statement, says "not documented" instead of guessing, asks back when a key input is missing, and follows the newest document when two disagree.

We built three complete pipelines and chose the **hybrid RAG with Apertus-70B claims** as the final one (engine `hybrid70b`, branch `engine/hybrid-rag-70b`). Kev, our fine-tuned Apertus-8B gate, decides in about 0.1 s whether to answer, ask back or refuse. A hybrid search over 14,905 chunks, one per table row, sheet row or section, finds the evidence. Apertus-70B writes short claims, each with a word-for-word quote, and code drops every claim whose quote, numbers or product codes are not in the evidence.

| Live benchmark, 108 cases | Kev-gated core | **Hybrid RAG + 70B claims** | Clef hybrid runtime |
|---|---:|---:|---:|
| Correct outcome (answer, ask back or "not documented") | 74 | **93** | 86 |
| Core answer correct | 54 | **65** | 63 |
| Grounded core correct (with a supporting citation) | 39 | 42 | **49** |
| Strict pass | 39 | **41** | 33 |
| Median / p95 server latency | **0.39 s / 2.46 s** | 7.96 s / 27.95 s | 5.91 s / 8.59 s |

We chose it for five measured reasons, each in Section 2:

1. It gets the most outcomes, core answers and strict passes right on the one benchmark that has its own labels and scorer.
2. It is the most even across question origins, while the other two do best on the questions their authors tuned on.
3. Its search finds the right page first in 63 of 87 cases. The core pipeline's own search manages 29.
4. With the same code, the 70B writer reads tables far better than the 8B.
5. Apertus takes every decision: Kev gates the question and the 70B writes. In the Clef runtime, a non-Apertus model decides between answering and abstaining.

The price is speed. The 70B writer takes nearly all of the 8 s median, well above SFS's target of under 2 s.

## 2. How we chose the final pipeline

![How we reached the final pipeline](figures/fig_journey.png)

**Steps 1 to 4: the core pipeline.** We started from a plain baseline: keyword search over all pages, Apertus-8B writes, a verifier checks. It scored −4.5 on the 20 SFS practice questions, mostly because it could not resolve product codes. We then measured every change on 231 questions (the 20 practice questions plus 211 harder synthetic ones; scoring in Section 5) and kept a change only if it did not add false positives. Product facts moved into validated SQL tables and fixed templates. Gates learned to refuse prices and wind-load design and to ask back for a missing substrate or build-up thickness. Every claim was checked against its page. Kev replaced three 70B router calls (Section 4). The score went from +8 with 27 false positives on the first full run to +154.0 with 7, at 0.36 s median. This pipeline still runs in the app as `alpine`.

**Steps 5 and 6: three pipelines, shared benchmarks.** In parallel, teammates built a hybrid RAG pipeline with a 70B writer and the Clef runtime, which scores the retrieved evidence before writing. We ran all three untouched from their own branches, on the same machine and gateway, on four sets: the 108-case benchmark with its own labels and scorer, our 231, 34 product questions, and 87 gold pages for retrieval alone.

**Step 7: the live benchmark.** Each pipeline answered all 108 cases, 324 responses with no failed requests. The hybrid pipeline won on correct outcome, core answers and strict pass (table above).

**Why the hybrid pipeline, and not the other two.**

- **The 108 is the fairest test we have.** Every pipeline does best on the set its author tuned on. The core pipeline's +154.0 is on our own 231, which we built and tuned against. Split by origin, the hybrid pipeline is the most even. On the benchmark's own 63 cases it gets 50 outcomes and 31 core answers right with 4 wrong facts. On the 45 practice and product cases it gets 41 and 30, with none wrong. The core pipeline gets 34 and 21 on the benchmark's own cases, with 8 wrong facts.
- **Retrieval.** One chunk per table row and per sheet row, plus a reranker, put the gold page at rank 1 for 63 of 87 cases, against 29 for page-level BM25. The search takes about 0.4 s.
- **The 70B writer.** On the same code and index, the 70B gets 67 core answers right on the 108 against 42 for the 8B. The gap is in reading values from tables.
- **Clef.** It ranked second on the live benchmark, but its answer-or-abstain decision is made by Cloudflare's clef-flash, a model on a Qwen3.5-9B base. That is a risk under the challenge's model rules. It also fell to 75 false positives on our 231 and 12 on the product questions.

**What we gave up.** The core pipeline is 20 times faster and the only one that is safe on trap questions. On our 231, the hybrid pipeline gives 81 confident answers the documents do not support. It has no premise check for nonexistent lengths and no slot rules that ask back for a missing substrate (Section 6). We tried to get both: the core front end with the hybrid search as a second list. It kept the core pipeline's score on the 231 (+154.0, 7 false positives) but reached only 77 outcomes on the 108. A router that sends each question to one pipeline or the other also lost to the core pipeline alone on the 231.

**What did not work.**

| Tried | Measured effect | Decision |
|---|---|---|
| Apertus-8B as the hybrid pipeline's writer | 42 core answers on the 108, against 67 with the 70B | 70B writes |
| Dense vectors on whole pages (core pipeline) | −25 points, +10 false positives: loosely related pages misled the writer | Dense search only over row-level chunks, behind a reranker |
| Free-text 8B answers without claim checks | about 56 real false positives on the 231 | Every claim needs a quote that is in the evidence |
| Scoring the evidence packet with Clef | best on its home benchmark, 75 false positives on the 231 | Not shipped; non-Apertus decision model |
| Routing each question to one of the pipelines | below the core pipeline alone on the 231 | One pipeline |

## 3. Final architecture

![Hybrid RAG + 70B claims: how the SFS assistant is built](figures/fig_architecture.png)

| Component | What it does |
|---|---|
| Ingestion | Docling with OCR reads all four languages. Of the 819 files, 588 are read and 147 skipped on purpose (memo attachments such as the 2017 catalogue and old approvals, declarations in other languages, videos without speech). Every table row, sheet row and section becomes one chunk with its file and page: 14,905 chunks, 7,879 of them table rows and 718 sheet rows. 6,145 duplicate pages across languages and editions are removed. Codes, lengths and material numbers also go into fact tables (about 4,900 rows). |
| Newest wins | Each document carries a version flag. A supersession table records 57 replaced rows from the yearly memos; replaced versions lose in search. |
| Kev gate | Runs in parallel with the searches. Refuses when Kev calls a question non-technical (price, web shop, wind-load design, other makers, off-topic) with confidence ≥ 0.90; asks back when Kev calls it vague with confidence ≥ 0.6 and no product is named. |
| Search | Exact code and material-number matching, BM25 and BGE-M3 dense search, fused with reciprocal rank fusion and reranked by bge-reranker-v2-m3. At most 3 chunks per document. |
| Evidence | The exact product row, and the variant row when a variant is named, goes first; then the reranked chunks. |
| Writer | Apertus-70B returns JSON claims. Each claim cites 1 to 3 evidence items and carries a word-for-word quote. |
| Verifier | Code, no model. A claim is dropped if its quote, a number or a product code is not in the cited evidence, if it names the wrong product, or if it takes a value from another product's or variant's row. If nothing survives: "not documented", with the closest pages as sources. |
| Answer | Text with at most 3 citations (file and page) and a confidence line; a source opens the PDF on the cited page. |

**Deployment and target.** At the event, the app, Kev, the index, the embedder and the reranker run on one rented GPU node (DataCrunch, RTX PRO 6000, 96 GB), all bound to 127.0.0.1; the chat is reached through an SSH tunnel. Apertus-70B comes from CSCS through the Keera gateway (OpenAI-compatible). Every model has open weights. Our target is SFS's own infrastructure. The runtime needs an OpenAI-compatible Apertus v1.5 endpoint, one GPU for Kev, the embedder and the reranker, the SQLite index and a Python process. Moving on premises or air-gapped changes the endpoint URLs: `LLM_BASE_URL` points to a self-hosted vLLM server with the open weights. Kev fits on one GPU; the 70B needs several data-centre GPUs or quantisation. We have not yet run Apertus self-hosted. In SFS's Azure environment, ingestion becomes a scheduled Databricks job, Apertus and Kev run on Databricks Model Serving or a vLLM container, and the app runs as a container behind SFS's sign-in.

**Operation.** A new document release means rerunning ingestion; the version flags and the supersession table keep the newest document first. For expert review, the app has a review page: an expert runs a list of questions through the live assistant and picks a verdict per answer (correct, partial, wrong, should refuse, should ask, needless refusal). It is tested, but no expert verdicts exist yet.

## 4. Use of Apertus

Apertus takes every model decision at runtime: Kev (Apertus-8B with our adapter) decides whether to answer, and Apertus-70B writes. We measured both models on the gateway first: the 70B writes about 10 tokens per second, the 8B about 160. The core pipeline therefore used the 70B only for one-token checks. The hybrid pipeline accepts the 70B's time as the writer because it reads tables better (Section 2), and leaves the fast decision to the 8B.

**Kev.** We trained a decision model with Kev (github.com/jaredpalmer/kev at 0588f85), using the Apertus patch from the Parlamentsthemen project plus our own fix. It adds a rank-16 LoRA adapter and pointer heads to the frozen Apertus-v1.5-8B and returns category, question type and "underspecified" in one call (about 0.1 s on the GPU node). The first adapter trained for 35 minutes on one A100 (Hugging Face Jobs, about $1.50) for 2 epochs. Its data was 870 question and label records in the style of the practice set (no SFS document text, no test questions) plus 2,500 replay records from Kev's public suite. On held-out questions it beat the 70B router: category accuracy 0.889 against 0.806, question type 0.826 against 0.652. In the core pipeline it also beat the 70B router end to end (+82.0 with 20 false positives against +71.5 with 22) and halved the gates' p95 time. The deployed adapter (`alpine-descent/sfs-kev-apertus8b` on Hugging Face) was retrained `[data, epochs]`.

| Model (version) | Role | At runtime |
|---|---|---|
| Apertus-v1.5-70B (`apertus-v1-5-70b`) | Writes the claims; judge in our 231 evaluation | Yes, Keera gateway |
| Kev: Apertus-v1.5-8B + LoRA r16 + pointer heads (`alpine-descent/sfs-kev-apertus8b`) | Gate: answer, ask back or refuse | Yes, self-hosted on the GPU node |
| BAAI/bge-m3 | Dense embeddings of the chunks and the question | Yes |
| BAAI/bge-reranker-v2-m3 | Reranks the fused search list | Yes |
| Docling with RapidOCR | Reads documents and scanned pages into text and table rows | Ingestion only |
| Claude Opus 5.5 (closed); `[other development tools]` | Coding assistant, synthetic questions, Kev training labels | No: development only |

## 5. Evaluation

**Sets.**

- **The 108-case benchmark (Revision 3)** has its own labels and scorer. "Outcome" means the right kind of response: answer, ask back or "not documented". "Core" means the core facts are right. "Grounded" adds a supporting citation. "Strict" passes every check. 23 cases are traps that must not be answered.
- **Our 231** are the 10 training and 10 extra practice questions from SFS plus 211 synthetic questions that Claude Opus 5.5 wrote from document pages; a script reopened every cited page and checked each number and code. About half expect no answer: prices, web shop, wind-load design, other manufacturers, products or lengths that do not exist. A false positive scores −3, a correct answer, refusal or question back +1, and a needless refusal or question −0.5. An Apertus-70B judge handles paraphrases.
- **34 product questions** are material-number and pack-unit lookups, 7 of them for lengths that do not exist.
- **Retrieval** is scored on the 87 benchmark cases with a gold page; a hit needs the same file and the same page.

The 5 SFS test questions were never used for tuning.

**Results.**

| Set | Hybrid RAG + 70B | Kev-gated core | Clef runtime |
|---|---|---|---|
| Live 108: outcome / core / grounded / strict | **93 / 65** / 42 / **41** | 74 / 54 / 39 / 39 | 86 / 63 / **49** / 33 |
| Our 231: score, false positives | −125.0, 81 | **+154.0, 7** | −131.5, 75 |
| 34 products: material number right, false positives | 26 (20 without pack unit), 2 | **27, 0** (and all 7 nonexistent lengths refused) | 15, 12 |
| Retrieval: gold page at rank 1, of 87 | **63** | 29 | not measured |

**What the numbers say.** The hybrid pipeline finds and reads the documents best; the core pipeline refuses and asks back best. The live run is one run on all three pipelines. The 231, product and retrieval rows come from separate runs on 5 December, the hybrid pipeline at commit `e0a2c55` and the core at `ad40700`. Some of the hybrid pipeline's false positives on the 231 are worded abstentions ("not in the documents") that the scorer counted as answers; in an earlier run that was 16 of 64. The rest are real. For example, it gives screw lengths for "160 mm insulation" without asking for the substrate, and describes a product instead of saying the asked length does not exist.

**Caveats.** The 231 are partly synthetic, and the core pipeline was developed against them. The Clef runtime was tuned on the benchmark's own cases. Each result is one run, and the gateway is not deterministic even at temperature 0: differences of 1 or 2 cases are within run-to-run noise.

## 6. Limitations

- **Speed.** The median answer takes 7.96 s and the p95 27.95 s, against SFS's target of under 2 s. Nearly all of it is the 70B writer.
- **Trap questions.** The pipeline has no premise check and no slot rules, so it can describe a product at a length that does not exist, or answer where it should ask for the substrate. The core pipeline handles this class with its premise check and slot rules, which keep it at 7 false positives on the 231. Putting them in front of the hybrid search and the 70B writer would be the next step; our earlier combination kept the core pipeline's 8B writer.
- **Dependencies.** Kev, the embedder and the reranker run on the GPU node. Without Kev, the pipeline still answers over all documents and reports a gate error.
- **Scope.** The pipeline answers one question at a time; concurrent calls are untested. The synthetic questions come from one model, and only 20 real SFS questions were available for tuning.

## 7. Reproducibility

- **Needs:** Python 3.12 and `uv`, an Apertus v1.5 endpoint, one GPU for Kev, the embedder and the reranker.
- **Index:** built from the SFS documents with `src/ingest` on `main` (`uv sync --extra ingest`). The phases and checks are in `docs/ingest-handover.md`.
- **Pipeline:** branch `engine/hybrid-rag-70b`. Copy `.env.example` to `.env` and set `LLM_API_KEY`, `SFS_INDEX_DIR`, `RETRIEVAL_MODEL_URL` (embedder and reranker, `src/retrieval/model_server.py`) and `KEV_ENDPOINT_URL`. A question file runs with `scripts/run_pipeline.py --gate core`.
- **App:** on `main`, `uv run uvicorn src.sfs_assistant.server:app --port 8000` serves the chat and the batch page; the review page is `src.sfs_assistant.review:app`. `scripts/engine_services.sh` starts the hybrid service (port 8201) and the Clef service (port 8203). The batch runner records `started_at`, `finished_at` and `duration_s` around each pipeline call, for any engine.
- **Benchmarks:** `uv run python -m scripts.bench_dev108 --engine hybrid70b` (the 108 cases), `scripts.bench_products` (34 product questions), `src.sfs_assistant.eval.run --engine hybrid70b --sets train,extra,synth --judge` (our 231). Every run and its commit is in `docs/cross-pipeline-results.md` and `docs/benchmarks/`.
- **Not in the repository:** the SFS documents and everything derived from them (including the index) and the synthetic questions. The Kev adapter is on Hugging Face (`alpine-descent/sfs-kev-apertus8b`).

## License

Text under CC BY 4.0, code under Apache-2.0. Apertus v1.5 is released under Apache-2.0 with an acceptable use policy. The SFS documents are not part of this repository.

## References

1. Project Apertus (ETH Zurich, EPFL, CSCS), Apertus v1.5: https://huggingface.co/swiss-ai/Apertus-v1.5-8B, https://huggingface.co/swiss-ai/Apertus-v1.5-70B
2. Kev decision models: https://github.com/jaredpalmer/kev; Apertus patch from Parlamentsthemen: https://github.com/prakash-aryan/parlamentsthemen
3. Docling, RapidOCR, BAAI bge-m3 and bge-reranker-v2-m3, SQLite, FastAPI
