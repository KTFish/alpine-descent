# Hack Apertus Basel — Challenge Partner: SFS

`team name`

Template repository for [Hack Apertus](https://hackapertus.ch/) submissions.
Every project keeps the same layout, so organizers and judges find the same
things in the same place.

Submissions must use the v1.5 Apertus model family.
The submission must comply with the [HackApertus T&C](https://hackapertus.ch/terms-and-conditions) and the [model and challenge requirements](https://hackapertus.notion.site/basel-challenges-model-requirements)

## The Flow

### Processing pipeline
```mermaid
flowchart LR
    A["PDFs / Excel Sheets"] --> B["Ingest & Preprocess"] --> Gate

    subgraph Gate["Filter Gate"]
        direction TB
        G1["Keera Gateway<br/>(Current Approach)"]
        G2["Kev + Apertus Base<br/>(Alternative — To Validate)"]
        G3["Cloudflare clef<br/>(Alternative — To Validate)"]
    end

    Gate --> Retrieval

    subgraph Retrieval["Retrieval"]
        direction TB
        R1["BM25<br/>(Placeholder)"]
        R2["Keyword Matching<br/>(Placeholder)"]
        R3["Reranking<br/>(Placeholder)"]
    end

    Retrieval --> D["Generation with Citations"]

    click G3 "https://huggingface.co/Cloudflare/clef" "Cloudflare clef on Hugging Face"

    style A fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style B fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style D fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style Gate fill:#f9fafb,stroke:#374151,color:#111827
    style Retrieval fill:#f9fafb,stroke:#374151,color:#111827
    style G1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style G2 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style G3 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style R1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style R2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style R3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
```

*Filter Gate: **Keera Gateway** (current approach) vs. **Kev + Apertus Base** or **[Cloudflare clef](https://huggingface.co/Cloudflare/clef)** (alternative ideas to validate). Retrieval modules are placeholders.*

### Evaluation & Performance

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
| `README.md` | The submission requirements |
| `technical_report.md` | The deeper write-up: architecture, evaluation, limitations |
| `challenge_description.md` | Complete Challenge description incl. deliverables 
| `LICENSE` | Apache-2.0 |
| `src/` | Your code |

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

### Git repo (URL)
- Create your repo from this template (**Use this template**).
- Keep the layout as it is: don't rename or move its files.
- Set the repo to PUBLIC (Settings --> Collaborators --> Manage Visibility)
- Submit the URL of YOUR Git repo.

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

## Getting started

1. Click **Use this template** to create your own repository.

## License

All Hack Apertus projects are open-sourced. Please check our Terms & Conditions for specific licensing details (6. What you build is open source): https://hackapertus.ch/terms-and-conditions

## Support

### FAQ
💡 https://hackapertus.ch/faq

### Contact

💬 In case you have questions, join the conversation on Discord. Alternatively, send an email to “hello@hackapertus.ch”.
