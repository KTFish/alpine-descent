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
    subgraph Legend1["Legend"]
        direction TB
        L1["Current Approach"]
        L2["Alternative (To Validate)"]
        L3["Placeholder (Not Implemented)"]
    end

    A["PDFs / Excel Sheets"] --> B["Ingest & Preprocess"] --> Gate

    subgraph Gate["Filter Gate"]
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

*Filter Gate: **Keera Gateway** (current approach) vs. **[Kev + Apertus Base](https://github.com/prakash-aryan/parlamentsthemen/blob/aea17bce503eac75d19a5b8b30f3c2e1bbe17ac5/third_party/kev/apertus.patch)** or **[Cloudflare clef](https://huggingface.co/Cloudflare/clef)** (alternative ideas to validate). Retrieval modules are placeholders.*

### Processing pipeline: Who works on what?

```mermaid
flowchart LR
    W1["Ingest and Preprocess<br/>Ashlem"] --> W2["Filter Gate<br/>Jan"] --> W3["RAG<br/>Amine"]

    style W1 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style W2 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style W3 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
```

### Keera Gateway: Granular Gate Questions

Instead of a single binary pass/fail check, the **Keera Gateway** runs a two-stage gate (`Stage 1: Q1+Q2` -> `Stage 2: Q3–Q5` + deterministic `Q6`) to short-circuit out-of-scope (`reject`) or underspecified (`clarify`) queries and narrow retrieval from 819 files down to candidate directories and files.

```mermaid
flowchart LR
    subgraph LegendGate["Legend"]
        direction TB
        LG1["Implemented (src/gate.py)"]
        LG2["Planned Extension"]
    end

    UQ["User Query<br/>(DE / EN / FR / IT)"]

    subgraph Keera["Keera Gateway (Two-Stage: Q1+Q2 -> Q3-Q5 + Deterministic Q6)"]
        direction TB
        Q1["Q1 classify_scope<br/>Technical SFS docs vs commercial, wind calc, or out-of-portfolio?"]
        Q2["Q2 check_sufficiency<br/>Generic missing-ID pairing (clarify) vs valid product/system?"]
        Q3["Q3 detect_product<br/>What are the available products?"]
        Q4["Q4 detect_material<br/>Steel, wood, concrete, or hardboard?"]
        Q5["Q5 route_doc_class<br/>Specs, rules, DoPs/ETA, FM, warranty, or FR Infos?"]
        Q6["Q6 extract_identifiers<br/>Language and exact product codes / brands?"]
    end

    UQ --> Q1
    UQ --> Q2
    UQ --> Q3
    UQ --> Q4
    UQ --> Q5
    UQ --> Q6

    subgraph EarlyExit["Early exit"]
        direction TB
        Exit1["Early Exit: Guided Redirect<br/>(Webshop, Roof Calc, Scope)"]
        Exit2["Early Exit: Clarifying Question<br/>(Ask for Product Codes)"]
    end

    Q1 -->|"out of scope"| Exit1
    Q2 -->|"missing codes"| Exit2

    subgraph Products["Products (Product Sheets — 57 Files)"]
        direction TB
        subgraph PRow1[" "]
            direction LR
            P1["01 System and Product Overview (1)"]
            P2["02 Fasteners (21)"]
            P3["03 Sleeves (8)"]
        end
        subgraph PRow2[" "]
            direction LR
            P4["04 Stress Plates (17)"]
            P5["05 Tools and Accessories (1)"]
            P6["06 Sika Private Label (9)"]
        end
    end

    subgraph Docs["Routed Document Subsets (from 819 Files)"]
        direction TB
        subgraph CatManuals["Catalogues and Manuals"]
            direction LR
            DC1["Catalogues (3)"]
            DC2["Operating Instructions (4)"]
        end
        subgraph DesignRules["Design Rules"]
            direction LR
            DR1["Hardboard Rules (4)"]
            DR2["isoweld Pull-through (1)"]
            DR3["Safety Factors Ym (1)"]
        end
        subgraph Approvals["Approvals and Compliance"]
            direction LR
            DA1["DoPs (101)"]
            DA2["FM CoC (25)"]
            DA3["ETA (2)"]
            DA4["EPDs (3)"]
        end
        subgraph Archive["Warranties and Archive"]
            direction LR
            DW1["Warranties (227)"]
            DW2["FR Infos (321)"]
        end
    end

    D5["Exact File Filter<br/>(1 to 3 Files)"]

    Q3 -->|"product"| Products
    Q3 -->|"catalogue / tool"| CatManuals
    Q4 -->|"hardboard / rules"| DesignRules
    Q4 -->|"substrate"| Products
    Q5 -->|"approvals"| Approvals
    Q5 -->|"warranty / archive"| Archive
    Q6 -->|"exact code"| D5
    Products --> D5
    Docs --> D5

    style LegendGate fill:#ffffff,stroke:#111827,color:#111827
    style Keera fill:#f9fafb,stroke:#374151,color:#111827
    style EarlyExit fill:#f9fafb,stroke:#374151,color:#111827
    style Products fill:#f9fafb,stroke:#374151,color:#111827
    style PRow1 fill:transparent,stroke:none
    style PRow2 fill:transparent,stroke:none
    style Docs fill:#f9fafb,stroke:#374151,color:#111827
    style CatManuals fill:#ffffff,stroke:#9ca3af,color:#111827
    style DesignRules fill:#ffffff,stroke:#9ca3af,color:#111827
    style Approvals fill:#ffffff,stroke:#9ca3af,color:#111827
    style Archive fill:#ffffff,stroke:#9ca3af,color:#111827

    style LG1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style Q1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b

    style LG2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Q2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Q3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Q4 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Q5 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Q6 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Exit1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Exit2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DC1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DC2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DR1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DR2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DR3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DA1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DA2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DA3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DA4 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DW1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style DW2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style D5 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style P1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style P2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style P3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style P4 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style P5 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style P6 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151

    style UQ fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
```

| Question | Type of Doc | Count | Example Doc Name | Languages / Formats | Scope & Routing Purpose |
| --- | --- | --- | --- | --- | --- |
| **Q1** `classify_scope` | Contact sheet & wind-calc training slides | 3 | `FR_Contact_Sheet_2026_04_27.pdf`, `Presentation_Training FM Calculations with Roof Calculator.pdf` | EN (PDF, TXT) | Short-circuit out-of-scope, commercial/pricing, or Roof Calculator queries before retrieval |
| **Q2** `check_sufficiency` | *Early-exit gate (no doc subset)* | — | — | — | Prompts user for missing product codes, substrate, or board brand before searching |
| **Q3** `detect_product` | Per-product technical datasheets (`Product Sheets`) | 57 | `BS-4.8_Product Sheet_EN_V3.01.pdf`, `ASTL-50_Product Sheet_EN_V3.01.pdf`, `Tools_and_Accessories_V2.05.pdf` | EN (PDF) | Single-SKU dimensions, materials, coatings, compatible substrates, and order codes across 6 product categories |
| **Q3** `detect_product` | General catalogues (`Catalogues`) | 3 | `SFS_Flachdach_Katalog_2025_DE_WEB.pdf`, `catalogue etanchéité 2025 final.pdf` | DE, FR, IT (PDF) | Portfolio-wide 2025 flat-roofing catalogues covering full product range, system pairings, and selection tables |
| **Q3** `detect_product` | Tool operating instructions (`Operating instructions`) | 4 | `Instructions IF240-C-M-IF240-B-M.pdf`, `Instructions isoweld-B.pdf` | EN / multilingual (PDF) | Equipment manuals for setting/welding tools (`IF240`, `IT260`, `isoweld-B`, `BSA`): setup, calibration, safety, maintenance |
| **Q4** `detect_material` | Hardboard pre-drilling recommendations | 4 | `2026_01_06 Hardboard pre-drilling recommendations_Georgia Pacific_DensDeck_en.pdf` | EN (PDF) | Board-specific pre-drilling rules (DensDeck, PowerPanel H2O, Solarrock, etc.) |
| **Q4** `detect_material` | System overview, pull-through table & product sheets | 59 | `System and Product Overview_FR fastening systems_EN_V4.01.pdf`, `isoweld Pull-through Values.xlsx` | EN (PDF, XLSX) | Substrate compatibility (steel, wood, concrete) and weld/pull-through strength tables |
| **Q5** `route_doc_class` | Declarations of Performance (`DoPs`) & `ETA` | 103 | `R50-LN_Declaration of Performance.pdf`, `ETA 23-0859-v2-2026-04-14.pdf` | EN / multilingual (PDF) | CE structural load ratings, European Technical Assessments, and compliance data |
| **Q5** `route_doc_class` | FM Approvals (`FM CoC documents`) & `EPDs` | 28 | `FM CoC_PR471770_20251124_RR248633_RP75n_Guardian R75.pdf`, `2024_03_14 SFS_EPD_isoweld.pdf` | EN (PDF) | Wind-uplift & fire certifications (FM) and environmental lifecycle declarations (EPD) |
| **Q5** `route_doc_class` | System warranties (`Warranties`) | 227 | `WD-20_Welding_dt-en_1225.pdf`, `WD-20_dt-en_1025_Sleeve_R50-LN.pdf` | DE-EN (PDF) | 10-, 15-, and 20-year warranty conditions by fastener/sleeve/welding system |
| **Q5** `route_doc_class` | Technical bulletins & archive (`FR Infos`) & `Ym` | 322 | `FR_Info 2022_002 Product Pruning IG-6,0.pdf`, `standard-values-for-ym-in-roof-calculator.pdf` | DE, EN, FR (PDF, JPG, TXT, SRT, DOCX, XLSX, PPTX) | 2015–2024 field bulletins, product pruning notices, test reports, and partial safety factors `Ym` |
| **Q6** `extract_identifiers` | Exact-code / language cross-filter | 1–3 | *Matched subset from above (e.g., `BS-4.8` + `EN`)* | DE / EN / FR / IT | Intersects detected product codes, board brands, and query language to narrow retrieval to 1–3 exact files |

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

```mermaid
flowchart LR
    Root["SFS Raw Dataset<br/>(819 files · 621 PDF, 144 JPG, 54 Office/Text)"]

    Root --> Specs
    Root --> Compliance
    Root --> Engineering
    Root --> Warranties
    Root --> Bulletins
    Root --> Admin

    subgraph Specs["Product Specs and Catalogues (131 files)"]
        direction TB
        S1["Catalogues<br/>(3 PDFs: DE, FR, IT)"]
        S2["Product Sheets<br/>(57 PDFs: Fasteners, Sleeves, Plates, Tools, Sika)"]
        S3["Operating Instructions<br/>(4 PDFs: IF240, IT260, isoweld-B, BSA)"]
        S4["FR Images<br/>(67 JPGs: Product and Application Photos)"]
    end

    subgraph Compliance["Approvals and Compliance (131 files)"]
        direction TB
        C1["DoPs — Declarations of Performance<br/>(101 PDFs: CE Load and Safety Ratings)"]
        C2["FM CoC — FM Approvals<br/>(25 PDFs: Wind-Uplift and Fire Certs)"]
        C3["ETA — European Technical Assessments<br/>(2 PDFs: EU Structural Approvals)"]
        C4["EPDs — Environmental Declarations<br/>(3 PDFs: CO2 and Lifecycle Data)"]
    end

    subgraph Engineering["Design Rules and Calculations (7 files)"]
        direction TB
        E1["isoweld Pull-through Values<br/>(1 XLSX: Weld Strength Table)"]
        E2["Partial Safety Factors Ym<br/>(1 PDF: Country Safety Multipliers)"]
        E3["Roof Calculator FM Calculations<br/>(1 PDF: Wind-Load Training Slides)"]
        E4["Hardboard Recommendations<br/>(4 PDFs: Pre-Drilling Rules)"]
    end

    subgraph Warranties["Warranties (227 files)"]
        direction TB
        W1["10 Years (77 PDFs)<br/>15 Years (88 PDFs)<br/>20 Years (62 PDFs)"]
    end

    subgraph Bulletins["FR Infos Archive 2015–2024 (321 files)"]
        direction TB
        B1["Technical Bulletins, Tests and Manuals<br/>(192 PDF, 77 JPG, 14 TXT, 13 SRT, 10 DOCX, 9 XLSX, 6 PPTX)"]
    end

    subgraph Admin["Legal and Contacts (2 files)"]
        direction TB
        A1["DISCLAIMER_READ_FIRST.txt (1 TXT)<br/>International Contact Sheet (1 PDF)"]
    end

    style Specs fill:#f9fafb,stroke:#374151,color:#111827
    style Compliance fill:#f9fafb,stroke:#374151,color:#111827
    style Engineering fill:#f9fafb,stroke:#374151,color:#111827
    style Warranties fill:#f9fafb,stroke:#374151,color:#111827
    style Bulletins fill:#f9fafb,stroke:#374151,color:#111827
    style Admin fill:#f9fafb,stroke:#374151,color:#111827

    style Root fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style S1 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style S2 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style S3 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style S4 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style C1 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style C2 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style C3 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style C4 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style E1 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style E2 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style E3 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style E4 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style W1 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style B1 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style A1 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
```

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
