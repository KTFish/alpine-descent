<div align="center">

<img src="docs/assets/logo.jpg" alt="Alpine Descent: Fasteners, Sleeves, Stress Plates" width="280">

<h1>Alpine Descent</h1>

<p><strong>SFS Product Knowledge Assistant</strong></p>

<p>
  <a href="https://huggingface.co/swiss-ai/Apertus-v1.5-8B"><img alt="Model: Apertus v1.5 8B" src="https://img.shields.io/badge/model-Apertus--v1.5--8B-FFD21E?logo=huggingface&logoColor=black"></a>
  <a href="https://huggingface.co/aminechr54/sfs-kev-apertus8b"><img alt="LoRA Adapter: sfs-kev-apertus8b" src="https://img.shields.io/badge/lora-sfs--kev--apertus8b-FFD21E?logo=huggingface&logoColor=black"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue"></a>
  <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="#the-challenge"><img alt="Partner: SFS" src="https://img.shields.io/badge/partner-SFS-0078D4"></a>
</p>

<p>
  <a href="#how-it-works">How it works</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#evaluation-and-results">Evaluation</a> ·
  <a href="#the-challenge">Challenge</a> ·
  <a href="#sfs-dataset">Dataset</a> ·
  <a href="#repository-structure">Structure</a> ·
  <a href="technical_report.md">Technical report</a>
</p>

</div>

**Alpine Descent** is a multilingual (`DE/EN/FR/IT`) product knowledge assistant built on **Apertus v1.5** for [Hack Apertus Basel](https://hackapertus.ch/) (Partner: **SFS**). It serves internal SFS construction engineers who know fastening systems but cannot memorize every specification across 819 unstructured documents.

Because a wrong fastener recommendation can fail on a roof in a storm, the assistant treats false positives as three times more costly than refusals. It reads product data from validated SQLite tables instead of a language model, enforces "newest document wins" in code, and verifies every generated claim against its cited page with Apertus-70B before answering.

*Compliant with the [HackApertus Terms & Conditions](https://hackapertus.ch/terms-and-conditions) and [model and challenge requirements](https://hackapertus.notion.site/basel-challenges-model-requirements).*

## How it works

Starting from a plain keyword-search and LLM-writer baseline (which scored `-4.5` on the 20 practice questions and `+8.0` with 27 false positives on our 231-question set), we improved the pipeline across nine measured steps:

![From baseline to final](figures/fig_journey.png)

1. **Product data from tables.** We parsed product ranges, catalogue articles, and sleeve-and-fastener selection tables into ten validated SQLite tables. Lookups copy checked rows into fixed templates instead of letting an LLM guess part numbers or lengths.
2. **Router before answering.** A fine-tuned Kev decision model on Apertus-8B (`aminechr54/sfs-kev-apertus8b`) classifies category, question type, and underspecified queries in about 0.1 s. Vague questions ("this screw", missing roof build-up) trigger a clarifying question back.
3. **Fail-closed claim verification.** Apertus-8B writes short JSON statements with verbatim quotes. Every quote, number, and product code must appear on the cited page, and Apertus-70B must return a one-token "supported" check (~0.17 s median). Failing claims are dropped; if none survive, the assistant replies "not documented".
4. **Newest document wins in code.** Yearly technical memos that replace a product or rule live in a supersession table checked at load time. Availability and successor questions read from that table, and search demotes superseded pages.
5. **Team merge.** We placed a teammate's retrieval (Docling + RapidOCR row chunks, `BAAI/bge-m3` dense search, and `BAAI/bge-reranker-v2-m3`) behind our gates and SQL tables, fusing it with our own search lists.

## Architecture

![How the assistant answers a question](figures/fig_system.png)

| Component | What it does | Runs on |
| --- | --- | --- |
| **Ingest** | Extracts page text with version headers, builds 10 validated SQLite fact tables and a supersession table; teammate ingest reads 588 of 819 files with Docling + RapidOCR into row chunks (147 skipped on purpose). | Once per document release; GPU for OCR and embeddings |
| **Normalise** | Detects language (`DE/EN/FR/IT`), product codes, material numbers, slots (substrate, clamping length `CL`, system), and question type. | CPU |
| **Gates (parallel)** | Runs SQL premise checks (does the code, length, or variant exist; was it replaced), the Kev router (decides price, shop, wind-load, and third-party refusals; keyword rules off), and two Apertus-8B scope checks. Falls back to Apertus-70B if Kev is unreachable. | CPU + one GPU for Kev |
| **Paths** | Premise traps return "not documented" with the documented range and nearest lengths. Missing substrate, build-up, or product triggers a question back. About 25 SQL templates answer lookups directly from tables; everything else goes to search. | CPU |
| **Search** | Fuses our lists (product pages, keyword search on the question and an Apertus-8B English rewrite, approval and warranty docs) with the teammate's reranked list (weight 2.0). Newest version wins; keeps top 8. | CPU + GPU node |
| **Write and verify** | Apertus-8B writes JSON statements (`text`, `source`, `quote`). Each statement requires its verbatim quote, matching numbers and codes on the page, and an Apertus-70B "supported" token. | Apertus endpoint |
| **Render and access** | Apertus-8B translates surviving statements with `(document, page)` citations and `KI Konfidenz: Hoch / Mittel / Niedrig`. Served via a FastAPI chat page (with PaddleOCR box-label photo support), review page, and batch runner. | Apertus endpoint + Python |

### Target deployment

At the hackathon, the pipeline runs on one rented GPU node (RTX PRO 6000, 96 GB) alongside the CSCS Apertus gateway. The target deployment is on-premise inside SFS infrastructure, or inside SFS's Azure environment (Databricks Model Serving or a vLLM container behind SFS sign-in). Pointing `LLM_BASE_URL` to a self-hosted vLLM server moves the system on-premise without code changes. The GPU is optional; without it, the pipeline falls back to the Apertus-70B router and our own search lists.

## Evaluation and results

We evaluated every change on 231 questions (10 SFS training + 10 SFS extra practice + 211 synthetic questions with traps, non-existent lengths, and out-of-scope prompts; we held out the 5 SFS test questions). Scoring weights asymmetric risk: `+1` for a correct answer, refusal, or question back, `-0.5` for a needless refusal or question, and `-3` for a false positive.

| Benchmark | Final pipeline (`ad40700`) | Comparison / notes |
| --- | --- | --- |
| **231-question set** | **+154.0** score, **7** false positives, **65** correct answers; median **0.36 s**, p95 **2.2 s** | First full run (C4): `+8.0`, 27 FP, median 0.93 s, p95 3.17 s. Ours without teammate search: `+154.5`, 6 FP, 63 correct. |
| **34 product questions** | **34 / 34** (27 answers, 7 correct refusals), **0** false positives | Verified across product and refusal cases. |
| **108-case benchmark** | **77 / 56 / 33** (outcome / core / strict) | Ours before fixes: `77 / 54 / 31`. |
| **Retrieval only (87 gold pages)** | Gold page at rank 1: **63 / 87** (teammate search) vs. **29 / 87** (ours) | Teammate search finds the right page more than twice as often; our gates filter its false positives. |

### What did not work

- **Dense retrieval (`bge-m3`) on our own page index.** Scored `-25` points and added `+10` false positives because loosely related pages misled the writer. Removed from our index; dense search runs only inside the teammate's reranked list.
- **Keyword rules for price, shop, and wind load.** Switching them off (`keyword_rules=False`) gave the exact same `+154.0` score with 7 false positives; Kev handles these categories alone.
- **Teammate's full pipeline on our 231 questions.** Produced 81 false positives on traps and out-of-scope prompts. We kept only his retrieval behind our gates.
- **Opening more free-text answer paths.** Added 11 answers at the cost of 7 false positives; narrowed back to table paths.
- **Planning loop.** Reduced false positives but added 15 needless refusals; not merged.
- **Repairing broken writer JSON.** Increased false positives; turned off.
- **Apertus-70B as the writer.** Took about 39 s per answer. Restricted 70B to one-token verification checks.

## The challenge

**SFS Product Knowledge Assistant**: trusted answers from technical product documentation, targeting under 2 seconds median response time for internal SFS engineers.

## Resources and tools

Check the hackathon resources page for details: [Resources & Tools](https://hackapertus.notion.site/basel-resources-tools)

| Model | URL |
| --- | --- |
| Apertus v1.5 8B | [huggingface.co/swiss-ai/Apertus-v1.5-8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B) |
| Apertus v1.5 70B | [huggingface.co/swiss-ai/Apertus-v1.5-70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) |
| Kev Router LoRA (`sfs-kev-apertus8b`) | [huggingface.co/aminechr54/sfs-kev-apertus8b](https://huggingface.co/aminechr54/sfs-kev-apertus8b) |

## SFS dataset

Download: **https://we.tl/t-kNrVE1Boqb4Vxx0g** (zip, 1.05 GB, 819 files; link valid until 10 Dec 2026)

- PDF, Word, Excel, and PowerPoint documents in their original format; training videos are provided as transcripts (`.txt`/`.srt`).
- Personal and commercial data are blacked out in the documents.
- Read `DISCLAIMER_READ_FIRST.txt` in the zip before use: Hack Apertus use only, no other use without written approval of SFS Group Schweiz AG.
- **Do not commit the documents, extracted text, or embeddings to the repository.**

### Dataset overview (819 files)

The raw dataset covers **SFS Flat Roofing (`FR`) fastening systems**: screws/fasteners, plastic sleeves, stress plates (washers that distribute load on roof insulation), induction-welding (`isoweld`), and installation tools.

| Term / Folder | What it means |
| --- | --- |
| **Fasteners, Sleeves, Stress Plates** | The three core roof-fixing parts: metal screws (fasteners), plastic tubes (sleeves) that prevent thermal bridging or crushing, and flat washers (stress plates) that hold down insulation and membrane. |
| **isoweld** | SFS's induction-welding system: heats a coated stress plate through the roof membrane so it bonds without puncturing the waterproofing layer. |
| **DoPs** *(Declarations of Performance)* | Mandatory EU/CE legal documents stating tested mechanical strength, corrosion resistance, and fire/load ratings for each product. |
| **ETA** *(European Technical Assessment)* | Official EU-wide structural approval certifying that a fastening system is safe for flat-roof construction. |
| **FM CoC** *(FM Approvals Certificate of Compliance)* | Third-party insurance certification (widely required for commercial roofs) verifying wind-uplift and fire performance. |
| **EPDs** *(Environmental Product Declarations)* | Standardized sustainability sheets reporting carbon footprint and lifecycle environmental impact. |
| **Partial safety factors (`Ym`)** | Country-specific safety margin multipliers used when calculating how many fasteners a roof needs against wind uplift. |
| **FR Infos** *(Flat Roofing Infos)* | Chronological internal/customer bulletins (2015 to 2024) covering product updates, discontinued items, wind-uplift tests, tool manuals, and video transcripts. |

### Practice set

15 real questions in DE, EN, FR, and IT, each with a golden answer, must-have facts, must-not-say facts, and the source document and page. They include "not in the documents", out-of-scope, and clarifying-question cases.

- `practice_set/SFS_training_set_10.xlsx` (+ `.jsonl`): 10 questions to build and tune the assistant
- `practice_set/SFS_test_set_5.xlsx` (+ `.jsonl`): 5 questions to test it; never used for tuning
- `practice_set/SFS_extra_training_set_10.xlsx` (+ `.jsonl`): 10 more real questions with answers reviewed as correct by SFS experts

## Repository structure

| Path | What it is |
| --- | --- |
| `README.md` | Project overview, architecture, and evaluation summary |
| `technical_report.md`, `AlpineDescent_Report.pdf` | Full technical report (max 6 pages without references) |
| `figures/` | Architecture, pipeline journey, and Apertus usage figures |
| `challenge_description.md` | Challenge specification and deliverables |
| `LICENSE` | Apache-2.0 |
| `pyproject.toml`, `Makefile` | Dependencies, tooling, and task runners |
| `resources.py`, `resources/` | Resource path helper and local SFS dataset (gitignored) |
| `src/` | Filter gate (`gate.py`, `kev_gate.py`, `doc_mapper.py`) and RAG pipeline (`rag.py`); the full `alpine` engine (`src.sfs_assistant`) is on branch `feat/core-pipeline` (commit `ad40700`) |
| `scripts/` | Evaluation, benchmarking, and PDF export scripts |
| `tests/` | Unit tests |
| `docs/` | Design docs, evaluation history, and assets |
| `practice_set/` | Training and test QA sets |

## Environment and running

Copy `.env.example` to `.env` and set:

```text
LLM_NAME=<model name and version>
LLM_BASE_URL=<OpenAI-compatible endpoint base URL>
LLM_API_KEY=<API key>
SFS_DATA_DIR=<path to SFS documents outside the repository>
```

The final `alpine` pipeline (`src.sfs_assistant`, on branch `feat/core-pipeline` at commit `ad40700`) runs with Python 3.12 and `uv`:

```bash
# Build SQLite pages, fact tables, and supersession table once per release
uv run python -m src.sfs_assistant.ingest.build_pages
uv run python -m src.sfs_assistant.ingest.tables
uv run python -m src.sfs_assistant.ingest.load_supersession
uv run python -m src.sfs_assistant.ingest.aliases
uv run python -m src.sfs_assistant.ingest.visual

# Serve chat UI or review UI
uv run uvicorn src.sfs_assistant.server:app --port 8000
uv run uvicorn src.sfs_assistant.review:app --port 8010

# Run batch evaluation with measured timestamps
uv run python -m src.sfs_assistant.batch QUESTIONS.xlsx --warmup
uv run python -m src.sfs_assistant.eval.run --sets train,extra,synth --judge --tag NAME
```

## Submission requirements

1. **Technical report (PDF):** [technical_report.md](technical_report.md) and `AlpineDescent_Report.pdf` at the repository root (max 6 pages without references).
2. **Demo video (URL):** Max 2 min demo video linked in [technical_report.md](technical_report.md).
3. **Pitch deck (PDF):** Max 10 slides.

## Credits

- **[jaredpalmer/kev](https://github.com/jaredpalmer/kev)** and **[Parlamentsthemen Apertus patch](https://github.com/prakash-aryan/parlamentsthemen)**: used for `sfs-kev-apertus8b` router fine-tuning.
- **[HackApertus/basel-sfs](https://github.com/HackApertus/basel-sfs)**: Hack Apertus Basel hackathon template repository.
- **SFS (SFS Group Schweiz AG)**: partner company that provided the flat-roofing product dataset and evaluation QA sets.

## License

Code is licensed under [Apache-2.0](LICENSE) and report text under CC BY 4.0. All Hack Apertus projects are open-sourced per [Hack Apertus Terms & Conditions](https://hackapertus.ch/terms-and-conditions). SFS product documents are not part of this repository.
