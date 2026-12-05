<div align="center">

<img src="docs/assets/logo.jpg" alt="Alpine Descent — Fasteners, Sleeves, Stress Plates" width="280">

<h1>Alpine Descent</h1>

<p><strong>SFS Product Knowledge Assistant — Hack Apertus Basel.</strong></p>

<p>
  A multilingual RAG &amp; two-stage filter-gate assistant for SFS flat-roofing<br>
  fasteners, sleeves, and stress plates, powered by Apertus v1.5.
</p>

<p>
  <a href="https://huggingface.co/swiss-ai/Apertus-v1.5-8B"><img alt="Model: Apertus v1.5 8B" src="https://img.shields.io/badge/model-Apertus--v1.5--8B-FFD21E?logo=huggingface&logoColor=black"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue"></a>
  <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="#-the-challenge"><img alt="Partner: SFS" src="https://img.shields.io/badge/partner-SFS-0078D4"></a>
  <a href="#"><img alt="Demo: Placeholder" src="https://img.shields.io/badge/demo-coming%20soon-6b7280"></a>
  <a href="#"><img alt="Slides: Placeholder" src="https://img.shields.io/badge/slides-coming%20soon-6b7280"></a>
</p>

<p>
  <a href="#how-it-works">How it works</a> ·
  <a href="#the-flow">The Flow</a> ·
  <a href="#-the-challenge">Challenge</a> ·
  <a href="#-sfs-dataset">Dataset</a> ·
  <a href="#the-structure">Structure</a>
</p>

</div>

---

Template repository for [Hack Apertus](https://hackapertus.ch/) submissions (Challenge Partner: **SFS**, Team **Alpine Descent**).
Every project keeps the same layout, so organizers and judges find the same
things in the same place.

Submissions must use the v1.5 Apertus model family.
The submission must comply with the [HackApertus T&C](https://hackapertus.ch/terms-and-conditions) and the [model and challenge requirements](https://hackapertus.notion.site/basel-challenges-model-requirements)

## How it works

```mermaid
flowchart LR
    subgraph Legend1["Legend"]
        direction TB
        L1["Current Approach"]
        L2["Alternative (To Validate)"]
        L3["Placeholder (Not Implemented)"]
    end

    A["PDFs / Excel Sheets<br/>(resources/raw/)"] --> Ingest

    subgraph Ingest["Ingest and Preprocess"]
        direction TB
        I1["PDF Parsing<br/>(Placeholder)"]
        I2["Table Extraction<br/>(Placeholder)"]
        I3["Deduplication<br/>(Placeholder)"]
    end

    Ingest --> Gate

    subgraph Gate["Filter Gate (src/gate.py)"]
        direction TB
        G1["Keera Gateway<br/>(Current Approach)"]
        G2["Kev + Apertus Base ↗<br/>(Alternative — To Validate)"]
        G3["Cloudflare clef ↗<br/>(Alternative — To Validate)"]
    end

    Gate --> Retrieval

    subgraph Retrieval["Retrieval"]
        direction TB
        R1["BM25<br/>(Placeholder)"]
        R2["Keyword Matching<br/>(Placeholder)"]
        R3["Reranking<br/>(Placeholder)"]
    end

    Retrieval --> D["Generation with Citations"]

    click G2 "https://github.com/prakash-aryan/parlamentsthemen/blob/aea17bce503eac75d19a5b8b30f3c2e1bbe17ac5/third_party/kev/apertus.patch" "Kev + Apertus patch on GitHub"
    click G3 "https://huggingface.co/Cloudflare/clef" "Cloudflare clef on Hugging Face"

    style Legend1 fill:#ffffff,stroke:#111827,color:#111827
    style L1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style L2 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style L3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style A fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style D fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style Ingest fill:#f9fafb,stroke:#374151,color:#111827
    style Gate fill:#f9fafb,stroke:#374151,color:#111827
    style Retrieval fill:#f9fafb,stroke:#374151,color:#111827
    style I1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style I2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style I3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style G1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style G2 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style G3 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style R1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style R2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style R3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
```

## The Flow

### Processing pipeline

See the [Pipeline Context](docs/designs/filter-gate-baseline-using-keera-gateway-endpoint.md#pipeline-context) diagram and [Two-Stage Gate Architecture (`Q1`–`Q6`)](docs/designs/filter-gate-baseline-using-keera-gateway-endpoint.md#two-stage-gate-architecture-q1q6) in the Filter Gate design doc, and [Who works on what](docs/designs/who-does-what.md) for team ownership.

*Filter Gate: **Keera Gateway** (current approach) vs. **[Kev + Apertus Base](https://github.com/prakash-aryan/parlamentsthemen/blob/aea17bce503eac75d19a5b8b30f3c2e1bbe17ac5/third_party/kev/apertus.patch)** or **[Cloudflare clef](https://huggingface.co/Cloudflare/clef)** (alternative ideas to validate). Retrieval modules are placeholders.*

### Evaluation & Performance

The published Alpine Descent benchmark consists of the **108 Revision 3 development cases**. The internal evaluation set is administered separately and its records and results stay internal. The five official SFS test questions and the organizer’s final assessment are separate from the team benchmark and from each other.

Download the [repaired benchmark kit](https://github.com/KTFish/alpinedescent/releases/tag/team-benchmark-rev3-repaired-r2) for the questions, reviewed labels, pinned SQLite snapshot, and scorer.


```mermaid
flowchart LR
    subgraph Legend["Legend"]
        direction TB
        LEG1["Implemented"]
        LEG2["Not Yet Implemented"]
    end

    subgraph Data["Evaluation Datasets"]
        direction TB
        D1["Practice Set<br/>(25 Golden QAs)"]
        D2["Synthetic Set<br/>(From 819 Docs)"]
    end

    subgraph GateEval["Filter Gate Eval"]
        direction LR
        GF1["In/Out-of-Scope F1"]
        GF2["Abstention Rate"]
    end

    subgraph RetEval["Retrieval Eval"]
        direction LR
        RE1["Recall@K"]
        RE2["Doc + Page Hit"]
    end

    subgraph GenEval["Generation Eval"]
        direction LR
        GE1["Must-Have / Must-Not-Say"]
        GE2["Citation Faithfulness"]
    end

    subgraph E2E["E2E Eval"]
        direction TB
        E1["Latency SLA<br/>< 2s Target · 2–5s Slow · > 10s Fail"]
        E2["Answer Quality & Citations"]
        E3["Multilingual (DE/EN/FR/IT)"]
    end

    Data --> GateEval --> E2E
    Data --> RetEval --> E2E
    Data --> GenEval --> E2E

    style Legend fill:#ffffff,stroke:#111827,color:#111827
    style Data fill:#f9fafb,stroke:#374151,color:#111827
    style GateEval fill:#f9fafb,stroke:#374151,color:#111827
    style RetEval fill:#f9fafb,stroke:#374151,color:#111827
    style GenEval fill:#f9fafb,stroke:#374151,color:#111827
    style E2E fill:#f9fafb,stroke:#374151,color:#111827

    style LEG1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style D1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style GF1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style GF2 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b

    style LEG2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style D2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style RE1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style RE2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style GE1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style GE2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style E1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style E2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style E3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
```

| Metric Name | Why Proposed? | Component Evaluated |
| --- | --- | --- |
| **In/Out-of-Scope F1** | Measures how accurately the filter gate separates answerable SFS product questions from out-of-scope or unanswerable queries by balancing precision and recall. | Filter Gate |
| **Abstention Rate** | Tracks how often the system correctly refuses to answer when a query is out-of-scope or not covered in the documents instead of guessing. | Filter Gate |
| **Recall@K** | Measures whether the relevant source chunk appears anywhere within the top *K* retrieved results. | Retrieval |
| **Doc + Page Hit** | Checks whether retrieval surfaces the exact ground-truth source document and page number for a given question. | Retrieval |
| **Must-Have / Must-Not-Say** | Verifies that the generated answer includes all required golden facts while avoiding any forbidden or misleading claims. | Generation |
| **Citation Faithfulness** | Measures whether every document and page cited in the generated answer actually supports the claims made. | Generation |
| **Latency SLA (`< 2s` Target · `2–5s` Slow · `> 10s` Fail)** | Tracks end-to-end response time from query to final answer against the 2-second target, 5-second slow threshold, and 10-second failure limit. | End-to-End (E2E) |
| **Answer Quality & Citations** | Evaluates overall end-to-end correctness, completeness, and groundedness of the final response with its sources. | End-to-End (E2E) |
| **Multilingual (DE/EN/FR/IT)** | Verifies that answer quality and citation accuracy hold consistently across German, English, French, and Italian queries. | End-to-End (E2E) |

- **Performance (E2E Latency)**: `< 2s` target (perfect), `2–5s` acceptable but slow, `> 10s` fail. Track per-stage latency (`gate` + `retrieval` + `generation`) to stay within budget.
- **Quality & Dataset Size**: Current practice set is small (25 questions). Expand with synthetic QAs (including negative / out-of-scope and multilingual DE/EN/FR/IT cases) generated from the 819 SFS documents.
- **Other Checks**: Deterministic citation checks (exact source doc + page), abstention accuracy ("not in documents"), LLM-as-a-Judge for must-have / must-not-say facts, and query/embedding caching for `< 2s` responses.

## 🎯 The Challenge

SFS Product Knowledge Assistant -
Trusted answers from technical product documentation

## 🔧 Resources & Tools

Check our resources & tools page for detailed information:
[Resources & Tools](https://hackapertus.notion.site/basel-resources-tools)

| Models           | URL                                      |
|------------------|------------------------------------------|
| Apertus v1.5 8B  | [huggingface.co/swiss-ai/Apertus-v1.5-8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B)  |
| Apertus v1.5 70B | [huggingface.co/swiss-ai/Apertus-v1.5-70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) |

## 📂 SFS Dataset

Download: **https://we.tl/t-kNrVE1Boqb4Vxx0g** (zip, 1.05 GB, 819 files; link valid until 10 Dec 2026)

- PDF, Word, Excel and PowerPoint documents in their original format; training videos are provided as transcripts (.txt/.srt).
- Personal and commercial data are blacked out in the documents.
- Read `DISCLAIMER_READ_FIRST.txt` in the zip before use: Hack Apertus use only, no other use without written approval of SFS Group Schweiz AG.
- **Do not commit the documents, extracted text or embeddings to your repository.** Link to this download instead.

### Dataset Overview (819 Files — Plain-English Guide)

The raw dataset covers **SFS Flat Roofing (`FR`) fastening systems** — screws/fasteners, plastic sleeves, stress plates (washers that distribute load on roof insulation), induction-welding (`isoweld`), and installation tools.

| Term / Folder | What it means (without a construction background) |
| --- | --- |
| **Fasteners, Sleeves, Stress Plates** | The 3 core roof-fixing parts: metal **screws** (fasteners), plastic **tubes** (sleeves) that prevent thermal bridging/crushing, and flat **washers** (stress plates) that hold down insulation/membrane. |
| **isoweld** | SFS's induction-welding system: heats a coated stress plate through the roof membrane so it bonds without puncturing the waterproofing layer. |
| **DoPs** *(Declarations of Performance)* | Mandatory EU/CE legal documents stating tested mechanical strength, corrosion resistance, and fire/load ratings for each product. |
| **ETA** *(European Technical Assessment)* | Official EU-wide structural approval certifying that a fastening system is safe for flat-roof construction. |
| **FM CoC** *(FM Approvals Certificate of Compliance)* | Third-party insurance certification (widely required for commercial roofs) verifying wind-uplift and fire performance. |
| **EPDs** *(Environmental Product Declarations)* | Standardized sustainability sheets reporting carbon footprint and lifecycle environmental impact. |
| **Partial safety factors (`Ym`)** | Country-specific safety margin multipliers used when calculating how many fasteners a roof needs against wind uplift. |
| **FR Infos** *(Flat Roofing Infos)* | Chronological internal/customer bulletins (2015–2024) covering product updates, discontinued items, wind-uplift tests, tool manuals, and video transcripts. |

### Practice set: training and test questions with golden answers

15 real questions in DE, EN, FR and IT, each with a golden answer, must-have facts, must-not-say facts and the source document + page. They include "not in the documents", out-of-scope and clarifying-question cases.

- `practice_set/SFS_training_set_10.xlsx` (+ `.jsonl`): 10 questions to build and tune your assistant
- `practice_set/SFS_test_set_5.xlsx` (+ `.jsonl`): 5 questions to test it; do not tune on them
- `practice_set/SFS_extra_training_set_10.xlsx` (+ `.jsonl`): 10 more real questions with answers reviewed as correct by SFS experts (no must-have facts or page references)

### Final assessment

SFS keeps a separate final question set that is not shared. At the end of the hackathon, when your bot is ready, you receive the final questions without answers. Run them through your bot and hand the answers (with sources and response time) back to the SFS mentor, who scores them for the final presentation.

## The structure

Keep the files and directories as shown below — don't rename or move them.

| Path | What it is |
| --- | --- |
| `README.md` | Project overview, pipeline, and submission requirements |
| `technical_report.md` | Architecture, evaluation, and limitations |
| `challenge_description.md` | Challenge specification and deliverables |
| `LICENSE` | Apache-2.0 |
| `pyproject.toml`, `Makefile` | Dependencies, tooling, and task runners |
| `resources.py`, `resources/` | Resource path helper and local SFS dataset (gitignored) |
| `src/` | Filter gate (`gate.py`, `doc_mapper.py`) and pipeline code |
| `scripts/` | Evaluation scripts (`eval_gate.py`) |
| `tests/` | Unit tests (`test_gate.py`) |
| `docs/` | Design docs, event context, and assets |
| `practice_set/` | Training and test QA sets |

## Environment

- Include instructions for running the project in your technical report.
- Use the following environment variables:
```
LLM_NAME — name and version of the model
LLM_BASE_URL — endpoint base URL
LLM_API_KEY — your API key
```

## 📦 Submission Requirements & Deliverables

The submission must:
1. follow the template repo and include all prerequisite files and definitions
2. run end-to-end when judges try to run it

### Technical Report (pdf)
- Update [technical_report.md](technical_report.md) in this repository with all the details for your submission.
- Upload a pdf of your technical report to the root of the repo, named as `TeamName_Report.pdf`.
- Format: pdf, max. 6 pages w/o references
- Submit the pdf of the technical report.

### Demo video (URL)
- Max. 2 min demo video of your prototype
- Add the link to the **Demo** field at the top of [technical_report.md](technical_report.md)
- Submit the URL of the video.

### Pitch deck (pdf)
- Max. 10 slides

## License

All Hack Apertus projects are open-sourced. Please check our Terms & Conditions for specific licensing details (6. What you build is open source): https://hackapertus.ch/terms-and-conditions
