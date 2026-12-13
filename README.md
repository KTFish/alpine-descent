<div align="center">

<img src="figures/logo.jpg" alt="Alpine Descent: Fasteners, Sleeves, Stress Plates" width="280">

<h1>Alpine Descent</h1>

<p><strong>SFS Product Knowledge Assistant</strong></p>

<p>
  <a href="https://huggingface.co/swiss-ai/Apertus-v1.5-70B"><img alt="Writer: Apertus v1.5 70B" src="https://img.shields.io/badge/writer-Apertus--v1.5--70B-FFD21E?logo=huggingface&logoColor=black"></a>
  <a href="https://huggingface.co/swiss-ai/Apertus-v1.5-8B"><img alt="Gate base: Apertus v1.5 8B" src="https://img.shields.io/badge/gate-Apertus--v1.5--8B-FFD21E?logo=huggingface&logoColor=black"></a>
  <a href="https://huggingface.co/alpine-descent/sfs-kev-apertus8b"><img alt="LoRA adapter: sfs-kev-apertus8b" src="https://img.shields.io/badge/lora-sfs--kev--apertus8b-FFD21E?logo=huggingface&logoColor=black"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue"></a>
  <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="#the-challenge"><img alt="Partner: SFS" src="https://img.shields.io/badge/partner-SFS-0078D4"></a>
</p>

<p>
  <a href="#architecture">Architecture</a> ·
  <a href="#the-decision-layer-kev-on-apertus-8b">Kev gate</a> ·
  <a href="#results">Results</a> ·
  <a href="#three-pipelines">Three pipelines</a> ·
  <a href="#running-it">Running it</a> ·
  <a href="#sfs-dataset">Dataset</a> ·
  <a href="technical_report.md">Technical report</a>
</p>

</div>

**Alpine Descent** is a product knowledge assistant for SFS Group, built on **Apertus v1.5** at
[Hack Apertus Basel](https://hackapertus.ch/). It answers technical questions about SFS flat-roof fastening systems
in German, English, French and Italian, from more than 1 GB of unstructured documents: 819 catalogues, product
sheets, technical memos, approvals and spreadsheets. It is built for construction professionals who need the right
product information quickly, and could later support SFS employees as well.

A wrong fastener recommendation can fail on a roof in a storm, so the assistant answers only what the documents
state. Every fact cites file and page; when the documents don't say, it says so and points to the closest pages.
Our system had the fewest false positives and the fewest false negatives of any team.

Most hackathon projects add retrieval as a side feature. We built the whole project around it, with a research-based
approach: we read the recent papers on optimizing RAG systems, tested filters and rerankers, tuned a hybrid retrieval
setup and engineered the prompts. We wrote our own benchmark to compare three complete pipelines, and every choice in
the final system came out of measurements.

*Compliant with the [HackApertus Terms & Conditions](https://hackapertus.ch/terms-and-conditions) and
[model and challenge requirements](https://hackapertus.notion.site/basel-challenges-model-requirements).*

## Architecture

**Hybrid RAG + 70B claims**, the pipeline we presented and our best on correctness:

![Hybrid RAG + 70B claims: how the SFS assistant is built](figures/fig_architecture.png)

### Ingestion pipeline

Docling, with OCR for scanned pages, reads the 819 SFS files in all four languages. Every table row, sheet row and
section becomes one chunk that keeps its file and page, 14,905 in total. Product codes, lengths and material numbers
also go into fact tables, and a supersession table records which documents replace older ones. Each chunk gets a
BGE-M3 vector and BM25 keywords. Everything lives in one SQLite index.

### Retrieval pipeline

When a question comes in, exact code matching, BM25 and BGE-M3 search start right away. At the same time, Kev
(Apertus 8B with a LoRA adapter) decides in about 0.1 s whether to answer it, ask back, or refuse it as a price,
wind-load or off-topic question.

The result lists are fused with RRF and reranked by bge-reranker, with at most three chunks per document and the
newest version winning. The exact product row goes first in the evidence. Apertus 70B writes short claims from this
evidence, each with a word-for-word quote. Code then checks every claim: the quote, every number and every product
code must appear in the evidence, otherwise the claim is dropped. If nothing survives, the assistant says the
documents don't cover it and links the closest pages.

Every fact in the answer cites file and page, and clicking a source opens the PDF there. Everything runs on one GPU
node except the Apertus 70B calls, which go to CSCS through the Keera gateway.

## The decision layer: Kev on Apertus 8B

TypeSafe AI's Jev showed that a model can make fast decisions without generating any text. Kev is the open-source take
on that idea, built on Qwen. We swapped Kev's Qwen base for **Apertus 8B**, fine-tuned with **LoRA adapters**
([`alpine-descent/sfs-kev-apertus8b`](https://huggingface.co/alpine-descent/sfs-kev-apertus8b)), and adapted it to
SFS: we generated questions from the documents, labeled them ourselves with silver labels, and trained the model to
pick the right class for each question.

Before any retrieval result is used, Kev decides whether a question is worth answering, out of scope, or too unclear.
On our benchmark, which is kept separate from the fine-tuning data, the adapted model beat the version before
fine-tuning. Requests are routed accordingly, which saves compute and leaves **Apertus 70B**, the core of the system,
for the questions that need it.

## Results

Live benchmark: each pipeline ran all 108 Revision 3 cases (50 previously completed, 58 new), 324 responses scored
with no final request errors. Latency is the site-reported request duration.

| Metric | Kev-gated core pipeline | **Hybrid RAG + 70B claims** | Clef hybrid runtime |
| --- | ---: | ---: | ---: |
| Correct outcome | 74/108 | **93/108** | 86/108 |
| Core answer correct | 54/108 | **65/108** | 63/108 |
| Grounded core correct | 39/108 | 42/108 | **49/108** |
| Strict pass | 39/108 | **41/108** | 33/108 |
| Median server latency | **0.39 s** | 7.96 s | 5.91 s |
| p95 server latency | **2.46 s** | 27.95 s | 8.59 s |

Hybrid RAG + 70B claims gets the most outcomes right and passes the most cases strictly; the Kev-gated core pipeline is
the fastest; the Clef runtime grounds the most core answers. Nearly all of the hybrid pipeline's time is the 70B writer.

## Three pipelines

The pipelines differ in when they retrieve evidence and which model writes the claims. The web app runs all three and
can compare any two side by side.

| Pipeline | Approach | Where the code is |
| --- | --- | --- |
| **Hybrid RAG + 70B claims** | 70B writes the claims: Kev can ask or refuse, Apertus 70B writes from the evidence, code verifies quotes and numbers. | branch [`engine/hybrid-rag-70b`](../../tree/engine/hybrid-rag-70b); the app calls it as a service on port 8201 |
| **Kev-gated core pipeline** | Route first: SQL handles exact lookups from validated fact tables, Apertus 8B drafts the other answers, Apertus 70B checks their claims. | this branch: `src/sfs_assistant/` (the app's default `alpine` engine) |
| **Clef hybrid runtime** | Retrieve first: Clef scores the retrieved passages, a block triggers one hybrid retry, Apertus 8B writes if Clef allows it. | release [`clef-hybrid-runtime-v1`](../../releases/tag/clef-hybrid-runtime-v1); port 8203 |

The core pipeline's path from a `-4.5` baseline to `+154.0` on our 231-question set, with every step measured, is in
[`docs/final-pipeline-walkthrough.md`](docs/final-pipeline-walkthrough.md), [`docs/eval-history.md`](docs/eval-history.md)
and the [technical report](technical_report.md).

## Running it

Python 3.12 and [uv](https://docs.astral.sh/uv/). Copy `.env.example` to `.env` and set at least:

```text
LLM_NAME=<model name and version>
LLM_BASE_URL=<OpenAI-compatible endpoint base URL>
LLM_API_KEY=<API key>
SFS_DATA_DIR=<path to SFS documents outside the repository>
```

The web app (this branch) serves the chat at `/`, the pitch page (film, live chat, slides) at `/show`, and batch
questions from a file (xlsx / csv / json / xml in, xlsx / json out, engine selectable) at `/batch`:

```bash
uv run uvicorn src.sfs_assistant.server:app --port 8000
```

Each pipeline other than the default runs as its own service; the app finds it through
`src/sfs_assistant/engines/remote.py` (`SFS_ENGINE_<NAME>_URL` overrides the port). The wrappers are in
`src/sfs_assistant/engines/services/`. The hybrid pipeline needs its index (`SFS_INDEX_DIR`, built by `src/ingest`),
the Kev gate (`KEV_ENDPOINT_URL`) and the embedder and reranker service (`RETRIEVAL_MODEL_URL`); see the README on
its branch.

The core pipeline's own data is built once per document release:

```bash
uv run python -m src.sfs_assistant.ingest.build_pages
uv run python -m src.sfs_assistant.ingest.tables
uv run python -m src.sfs_assistant.ingest.load_supersession
uv run python -m src.sfs_assistant.ingest.aliases
uv run python -m src.sfs_assistant.ingest.visual

# batch run with measured timestamps; evaluation
uv run python -m src.sfs_assistant.batch QUESTIONS.xlsx --warmup
uv run python -m src.sfs_assistant.eval.run --sets train,extra,synth --judge --tag NAME
```

## The challenge

**SFS Product Knowledge Assistant**: trusted answers from technical product documentation, targeting under 2 seconds
median response time for internal SFS engineers.

Resources: [Hack Apertus resources and tools](https://hackapertus.notion.site/basel-resources-tools)

| Model | URL |
| --- | --- |
| Apertus v1.5 70B | [huggingface.co/swiss-ai/Apertus-v1.5-70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) |
| Apertus v1.5 8B | [huggingface.co/swiss-ai/Apertus-v1.5-8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B) |
| Kev LoRA (`sfs-kev-apertus8b`) | [huggingface.co/alpine-descent/sfs-kev-apertus8b](https://huggingface.co/alpine-descent/sfs-kev-apertus8b) |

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
| `README.md` | Project overview, architecture, and results |
| `technical_report.md`, `AlpineDescent_Report.pdf` | Technical report (max 6 pages without references) |
| `figures/` | Architecture diagram, journey figure (sources in `figures/src/`), and project logo |
| `src/sfs_assistant/` | The web app (chat, batch, review, pitch page) and the Kev-gated core pipeline; `engines/` connects the other pipelines |
| `src/ingest/` | Ingestion that builds the hybrid pipeline's index (Docling + OCR, fact tables, BGE-M3 vectors) |
| `src/` (other) | Filter gate (`gate.py`, `kev_gate.py`, `doc_mapper.py`) and the first RAG baseline (`rag.py`) |
| `docs/` | Walkthrough, decisions, evaluation history, benchmarks |
| `scripts/` | Evaluation, benchmarking, and PDF export scripts |
| `tests/` | Unit tests |
| `practice_set/` | Training and test QA sets |
| `LICENSE` | Apache-2.0 |

## Submission requirements

1. **Technical report (PDF):** [technical_report.md](technical_report.md) and `AlpineDescent_Report.pdf` at the repository root (max 6 pages without references).
2. **Demo video (URL):** Max 2 min demo video linked in [technical_report.md](technical_report.md).
3. **Pitch deck (PDF):** Max 10 slides.

## Credits

- **[jaredpalmer/kev](https://github.com/jaredpalmer/kev)** and **[Parlamentsthemen Apertus patch](https://github.com/prakash-aryan/parlamentsthemen)**: used for `sfs-kev-apertus8b` gate fine-tuning.
- **[HackApertus/basel-sfs](https://github.com/HackApertus/basel-sfs)**: Hack Apertus Basel hackathon template repository.
- **SFS (SFS Group Schweiz AG)**: partner company that provided the flat-roofing product dataset and evaluation QA sets.

## License

Code is licensed under [Apache-2.0](LICENSE) and report text under CC BY 4.0. All Hack Apertus projects are open-sourced per [Hack Apertus Terms & Conditions](https://hackapertus.ch/terms-and-conditions). SFS product documents are not part of this repository.
