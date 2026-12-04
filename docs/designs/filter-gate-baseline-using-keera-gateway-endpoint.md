# Filter Gate: Two-Stage Taxonomy and Resource Routing (V2)

*   **Author:** Jan Karaś
*   **Status:** Implemented
*   **Date:** 2026-12-04

--------------------------------------------------------------------------------

## Overview

The Pre-Retrieval Filter Gate (`src/gate.py`) sits in front of the SFS (SFS Group Schweiz AG) flat-roof RAG pipeline. Instead of a single binary `handle` / `reject` check, V2 implements a two-stage gate using `apertus-v1-5-8b` on the CSCS (Swiss National Supercomputing Centre) Keera gateway (`https://gateway.keera.ch/api/v1`, an OpenAI-compatible API):

1.  **Stage 1 (Early Gate — `Q1` + `Q2`):** Classifies the raw user query into `handle`, `reject`, or `clarify` in one forced tool call (`classify_gate_stage1`), short-circuiting out-of-scope queries (`reject`) and genuinely underspecified pairing queries (`clarify`) before retrieval runs.
2.  **Stage 2 (Document Routing — `Q3`–`Q5` + deterministic `Q6`, only on `handle`):** Runs one forced tool call (`route_documents`) for product categories, substrate/material rules, and document classes (`Q3`–`Q5`), combined with deterministic in-process `Q6` identifier/language extraction (`extract_identifiers`), then maps those tags to candidate directories and narrowed files under `resources/raw/SFS_HackApertus_Basel_2026/` via a centralized `resources.py` helper.

--------------------------------------------------------------------------------

## The Problem

Internal SFS construction engineers submit queries in German, English, French, and Italian (`DE / EN / FR / IT`). The V1 binary gate (`handle | reject`) leaves three gaps:

1.  **Underspecified pairing queries (`FS-036`):** Passing *"Passt die Tülle auf unsere Schraube?"* downstream to full-corpus RAG lets the retriever pull combination tables and can cause the generator to guess a common screw/sleeve pair instead of asking for both product codes.
2.  **No pre-retrieval document narrowing:** Passing every `handle` query to all 819 documents forces retrieval to search across unrelated `FR Infos` (Flat Roofing Infos: chronological technical bulletins), `Warranties`, `DoPs` (Declarations of Performance), and `Product Sheets`.
3.  **Dataset path fragility:** The 819-file SFS corpus lives in `resources/raw/SFS_HackApertus_Basel_2026/` (gitignored) and needs cwd-independent path resolution via a single `resources.py` helper rather than hardcoded relative paths.

The gate must not block valid system-level queries that lack SKU codes (`FS-004`: *"What is the difference between isofast, isotak and isoweld?"*) or unsupported-substrate queries (`FS-032`: pull-out value of `BS-6,1` on concrete) that require datasheet-grounded refusal and alternatives from downstream RAG.

--------------------------------------------------------------------------------

## Goals

*   **Three-Way Early Gate (`handle | reject | clarify`):**
    *   `reject`: Block off-topic chatter, commercial/ERP queries (pricing, quotes, stock, purchasing on the SFS Webshop/SAP, e.g., `FS-017`, `FS-024`), wind-load calculations (handled by the SFS Roof Calculator, e.g., `FS-027`), and third-party/out-of-portfolio topics (`FS-030`) with zero document mappings.
    *   `clarify`: Block genuinely underspecified pairing/dimension queries that use generic nouns without any product code, system family, or board brand (`FS-036`) with zero document mappings.
    *   `handle`: Pass valid technical queries (`FS-003` BS-6,1 lengths/material number, `FS-004` system comparison, `FS-006` Aquapanel pre-drilling, `FS-009` BS-6,1 RPM/tool) and unsupported-substrate queries (`FS-032`) to Stage 2 and downstream RAG.
*   **Tag-to-Resource Mapping (`Q3`–`Q6`):** Map detected product, material, document-class, and identifier tags to candidate directories/files under `resources/raw/SFS_HackApertus_Basel_2026/` via `resources.py` (`get_path(...)`), falling back to a widened candidate set if tags are empty or a Stage 2 call fails.
*   **Multilingual Support (`DE / EN / FR / IT`):** Handle queries consistently across all four languages listed in [README.md](../../README.md).
*   **Measurable Evaluation:** Evaluate 3-way gate accuracy, false-rejection rate, and tag-to-source alignment on [practice_set/SFS_training_set_10.jsonl](../../practice_set/SFS_training_set_10.jsonl).

--------------------------------------------------------------------------------

## Non-Goals

*   **No Downstream Retrieval or Answer Generation:** This component outputs the gate decision, diagnostic tags, and candidate file/directory paths; BM25, keyword matching, reranking, and grounded generation remain separate downstream stages.
*   **No Committing Corpus Files:** The 819 SFS documents under `resources/raw/` remain gitignored; only code, schemas, and lightweight tag mappings are committed.
*   **No Domain Routing Logic Inside `resources.py`:** Per [.agents/skills/resource-paths/SKILL.md](../../.agents/skills/resource-paths/SKILL.md), `resources.py` remains strictly a cwd-independent `get_path(...)` helper.
*   **No Local Model Hosting or Fine-Tuning in V2:** Inference remains on the Keera gateway (`apertus-v1-5-8b`); `kev` + `apertus.patch` and `Cloudflare/clef` remain deferred alternatives.

--------------------------------------------------------------------------------

## Open Questions

*   **`FR` Language Evaluation Coverage:** [practice_set/SFS_training_set_10.jsonl](../../practice_set/SFS_training_set_10.jsonl) contains 7 `DE`, 2 `EN`, 1 `IT`, and 0 `FR` queries; French (`FR`) routing accuracy requires synthetic or extra test cases before claiming 4-language parity.

--------------------------------------------------------------------------------

## Critical User Journeys (CUJs)

### CUJ 1: Valid Technical Query (Pass Through + Narrowed Docs)

*   **Given**: An SFS construction engineer submits a technical question naming a product, board brand, or system family (for example, `FS-003`, `FS-004`, `FS-006`, or `FS-009`).
*   **When**: Stage 1 (`Q1` + `Q2`) evaluates the query and returns `handle`, triggering Stage 2 (`Q3`–`Q5` + deterministic `Q6`).
*   **Then**: The gate returns `decision="handle"` along with resolved candidate directories/files under `resources/raw/SFS_HackApertus_Basel_2026/` (for example, `Product Sheets/02 Fasteners` for `BS-6,1` or `Hardboard recommendations` for `Knauf Aquapanel`).

### CUJ 2: Invalid Product-Substrate Query (Pass Through for Grounded Refusal)

*   **Given**: An SFS construction engineer asks for performance values of an SFS product on an unsupported substrate (for example, `FS-032`: pull-out value of `BS-6,1` on concrete).
*   **When**: Stage 1 evaluates the query without checking datasheets.
*   **Then**: Because the query names an SFS fastener in the flat-roof domain, Stage 1 returns `handle` and Stage 2 maps it to `Product Sheets/01 System and Product Overview` and `Product Sheets/02 Fasteners` (preserving the overview doc alongside `BS-6,1`) so downstream RAG can refuse the unsupported value and list documented concrete fasteners.

### CUJ 3: Underspecified Pairing Query (Early `clarify` Exit)

*   **Given**: An SFS construction engineer submits a pairing or sizing query using only generic nouns without product codes, system families, or board brands (for example, `FS-036`: *"Passt die Tülle auf unsere Schraube?"*).
*   **When**: Stage 1 (`Q1` + `Q2`) evaluates the query.
*   **Then**: `Q1` confirms it is in-domain and `Q2` returns `decision="clarify"` (`reason_category="underspecified"`) with empty doc mappings (`[]`), prompting the user for both missing product codes without invoking Stage 2 or RAG.

### CUJ 4: Commercial, Wind-Calc, or Out-of-Portfolio Query (Early `reject` Exit)

*   **Given**: An SFS construction engineer asks for pricing (`FS-017`, `FS-024`), building wind-load calculations (`FS-027`), third-party insulation boards (`FS-030`), competitor equivalents, or unrelated chatter.
*   **When**: Stage 1 (`Q1` + `Q2`) evaluates the query.
*   **Then**: `Q1` overrides `Q2` and returns `decision="reject"` with empty doc mappings (`[]`), skipping Stage 2 and downstream RAG.

--------------------------------------------------------------------------------

## Technical Plan (Architecture)

### Pipeline Context

The Filter Gate sits between document ingestion and retrieval in the overall SFS RAG pipeline (from [README.md](../../README.md)):

```mermaid
flowchart LR
    subgraph Legend1["Legend"]
        direction TB
        L1["Current Approach"]
        L2["Alternative (To Validate)"]
        L3["Placeholder (Not Implemented)"]
    end

    A["PDFs / Excel Sheets<br/>(resources/raw/)"] --> B["Ingest and Preprocess"] --> Gate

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

### Two-Stage Gate Architecture (`Q1`–`Q6`)

Instead of a single binary pass/fail check, the **Keera Gateway** runs a two-stage gate (`Stage 1: Q1+Q2` -> `Stage 2: Q3–Q5` + deterministic `Q6`) to short-circuit out-of-scope (`reject`) or underspecified (`clarify`) queries and narrow retrieval from 819 files down to candidate directories and files.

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

V2 updates the `README.md` taxonomy into a 2-LLM-call + deterministic `Q6` flow (`SFS_HackApertus_Basel_2026` under `resources/raw/`):

*   **DoPs**: Declarations of Performance (CE load/safety ratings)
*   **ETA**: European Technical Assessments (EU structural approvals)
*   **FM CoC**: FM Approvals Certificate of Compliance (wind-uplift/fire)
*   **EPDs**: Environmental Product Declarations
*   **Ym**: Partial safety factors (country-specific wind-load multipliers)
*   **FR Infos**: Flat Roofing Infos (2015–2024 technical bulletins and tests)

```mermaid
flowchart LR
    subgraph LegendGate["Legend"]
        direction TB
        LG1["Stage 1: Early Gate"]
        LG2["Stage 2: Tagging and Mapping"]
        LG3["Early Exit / No Doc Mapping"]
    end

    UQ["User Query<br/>(DE / EN / FR / IT)"]

    subgraph Stage1["Stage 1: Early Gate (1 Tool Call)"]
        direction TB
        Q1["Q1 classify_scope<br/>Technical SFS docs vs commercial,<br/>wind calc, or out-of-portfolio?"]
        Q2["Q2 check_sufficiency<br/>Generic missing-ID pairing vs<br/>valid product/system/overview?"]
    end

    UQ --> Stage1

    subgraph EarlyExit["Early Exit (mapped_paths = [])"]
        direction TB
        Exit1["decision = reject<br/>(Webshop, Roof Calc, Out-of-Portfolio)"]
        Exit2["decision = clarify<br/>(Ask for Product Codes)"]
    end

    Q1 -->|"out of scope"| Exit1
    Q2 -->|"underspecified"| Exit2

    subgraph Stage2["Stage 2: Only on handle (1 LLM Call + Deterministic Q6)"]
        direction TB
        Q3["Q3 detect_product<br/>Fasteners, Sleeves, Plates,<br/>Tools, Sika, Catalogues"]
        Q4["Q4 detect_material<br/>Steel, Wood, Concrete,<br/>Hardboard, isoweld, Ym"]
        Q5["Q5 route_doc_class<br/>Specs, Rules, DoPs/ETA,<br/>FM/EPD, Warranties, FR Infos"]
        Q6["Q6 extract_identifiers (Deterministic)<br/>Language + exact SKU codes /<br/>board brands"]
    end

    Stage1 -->|"decision = handle"| Stage2

    subgraph Mapping["Tag-to-Resource Mapper (src/doc_mapper.py via resources.py)"]
        direction TB
        Products["Product Sheets (57)<br/>01 Overview · 02 Fasteners · 03 Sleeves<br/>04 Stress Plates · 05 Tools · 06 Sika"]
        CatManuals["Catalogues (3)<br/>Operating Instructions (4)"]
        DesignRules["Hardboard Rules (4)<br/>isoweld Pull-through (1) · Ym (1)"]
        Approvals["DoPs (101) · ETA (2)<br/>FM CoC (25) · EPDs (3)"]
        Archive["Warranties (227)<br/>FR Infos (321)"]
    end

    D5["Resolved Candidate Paths<br/>(resources/raw/SFS_HackApertus_Basel_2026/...)"]

    Q3 --> Products
    Q3 --> CatManuals
    Q4 --> DesignRules
    Q4 --> Products
    Q5 --> Approvals
    Q5 --> Archive
    Q6 --> D5
    Products --> D5
    CatManuals --> D5
    DesignRules --> D5
    Approvals --> D5
    Archive --> D5

    style LegendGate fill:#ffffff,stroke:#111827,color:#111827
    style Stage1 fill:#f9fafb,stroke:#374151,color:#111827
    style Stage2 fill:#f9fafb,stroke:#374151,color:#111827
    style EarlyExit fill:#f9fafb,stroke:#374151,color:#111827
    style Mapping fill:#f9fafb,stroke:#374151,color:#111827
    style LG1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style Q1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style Q2 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style LG2 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style Q3 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style Q4 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style Q5 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style Q6 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style LG3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Exit1 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Exit2 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Products fill:#f9fafb,stroke:#111827,stroke-width:1px,color:#111827
    style CatManuals fill:#f9fafb,stroke:#111827,stroke-width:1px,color:#111827
    style DesignRules fill:#f9fafb,stroke:#111827,stroke-width:1px,color:#111827
    style Approvals fill:#f9fafb,stroke:#111827,stroke-width:1px,color:#111827
    style Archive fill:#f9fafb,stroke:#111827,stroke-width:1px,color:#111827
    style D5 fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style UQ fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
```

### Decision, Tagging Schema & Tool Contracts

Shared tag schemas (`ProductTag`, `MaterialTag`, `DocClassTag`, `Identifiers`, `Stage2Tags`) live in `src/doc_mapper.py` and are imported by `src/gate.py` to avoid circular imports:

1.  **Stage 1 (`classify_gate_stage1` forced tool call):**
    *   Parameters: `decision: Literal["handle", "reject", "clarify"]`, `reason_category: Literal["in_domain", "off_topic", "commercial", "wind_calc", "out_of_portfolio", "underspecified"]`.
    *   Precedence rule: `Q1` (`reject`) overrides `Q2` (`clarify`). `clarify` is returned only when the query is in-domain and asks about a specific pairing/rule using generic nouns without product codes, system families, or board brands (`FS-036`).
2.  **Stage 2 (`route_documents` forced tool call + deterministic `Q6`, only on `decision == "handle"`):**
    *   `product_tags: list[Literal["overview", "fasteners", "sleeves", "stress_plates", "tools", "sika", "catalogues", "operating_instructions"]]`
    *   `material_tags: list[Literal["steel", "wood", "concrete", "hardboard", "isoweld_pullthrough", "safety_factors_ym"]]`
    *   `doc_class_tags: list[Literal["product_sheets", "catalogues", "operating_instructions", "design_rules", "dops", "eta", "fm_coc", "epds", "warranties", "fr_infos"]]`
    *   `identifiers: Identifiers(language: Literal["DE", "EN", "FR", "IT"] | None, product_codes: list[str], board_brands: list[str])` extracted deterministically by `extract_identifiers(query)`.
    *   Normalization: Stage 2 tool outputs are lowercased/validated against the `Literal` enums, dropping unrecognized enum strings before building `Stage2Tags`.
3.  **Gate Output (`FilterResult` in `src/gate.py`):**
    *   `classify_query(query: str, *, client=None, model=DEFAULT_MODEL, timeout=5.0, query_id: str | None = None) -> FilterResult`
    *   Fields: `decision`, `reason_category`, `tags: Stage2Tags | None`, `mapped_paths: list[str]` (relative to `raw/SFS_HackApertus_Basel_2026/`), `resolved_files: list[str]` (repo-root-relative paths when disk files exist, else `[]`), `fallback_triggered: bool`, `failed_questions: list[str]`, `latency_ms: float`.
    *   Downstream redirect/clarify contract: `reason_category` informs caller templates (e.g., `commercial` -> Webshop/SAP redirect; `wind_calc` -> Roof Calculator redirect; `out_of_portfolio` -> SFS flat-roof scope statement; `underspecified` -> ask for both sleeve and fastener codes).

### Tag-to-Directory Mapping & `resources.py`

1.  **`resources.py` at repository root:** Copied from `.agents/skills/resource-paths/assets/resources.py` (`get_path(element: str) -> str`), resolving against `resources/`. Callers (`src/doc_mapper.py`) wrap `Path(get_path(...))` so `mypy --strict` passes without altering the template signature.
2.  **Complete `TAG_TO_PATHS` mapping in `src/doc_mapper.py` (relative to `raw/SFS_HackApertus_Basel_2026/`):**
    *   `product_tags`: `overview` -> `Product Sheets/01 System and Product Overview`; `fasteners` -> `Product Sheets/02 Fasteners`; `sleeves` -> `Product Sheets/03 Sleeves`; `stress_plates` -> `Product Sheets/04 Stress Plates`; `tools` -> `Product Sheets/05 Tools and Accessories`, `Operating instructions`; `sika` -> `Product Sheets/06 Sika Private Label`; `catalogues` -> `Catalogues`; `operating_instructions` -> `Operating instructions`.
    *   `material_tags`: `steel` / `wood` / `concrete` -> `Product Sheets/01 System and Product Overview`, `Product Sheets/02 Fasteners`; `hardboard` -> `Hardboard recommendations`; `isoweld_pullthrough` -> `isoweld Pull-through Values`; `safety_factors_ym` -> `Partial safety factors Ym`.
    *   `doc_class_tags`: `product_sheets` -> `Product Sheets`; `catalogues` -> `Catalogues`; `operating_instructions` -> `Operating instructions`; `design_rules` -> `Hardboard recommendations`, `isoweld Pull-through Values`, `Partial safety factors Ym`; `dops` -> `DoPs`; `eta` -> `ETA`; `fm_coc` -> `FM CoC documents`; `epds` -> `EPDs`; `warranties` -> `Warranties`; `fr_infos` -> `FR Infos`.
3.  **Combination & Scoped `Q6` Narrowing:**
    *   **Union with specificity:** Combine deduplicated paths from `product_tags`, `material_tags`, and `doc_class_tags`. If any specific `Product Sheets/*` subdirectory is already present, omit the broad `"Product Sheets"` parent entry from `doc_class_tags="product_sheets"`.
    *   **Scoped `Q6` narrowing:** `product_codes` and `board_brands` filter filenames *only* inside per-SKU directories (`02 Fasteners`, `03 Sleeves`, `04 Stress Plates`, `06 Sika Private Label`, `DoPs`, `Warranties`, `FR Infos`) using normalized tokens (lowercased, `,` -> `.`, stripping spaces/hyphens/underscores, and stripping dimension suffixes like `×300` -> `BS-6.1` so `BS-6,1×300` matches `Product Sheet BS-6,1`). Overview, rule, and catalogue directories (`01 System and Product Overview`, `Catalogues`, `Hardboard recommendations`, `Partial safety factors Ym`, `isoweld Pull-through Values`, `Operating instructions`) are preserved unfiltered whenever selected so `FS-032` never loses `01 System and Product Overview`.
    *   **Language neutrality:** `Q6.language` is recorded as metadata only and never filters out `EN`-only datasheets for `DE / FR / IT` queries.

### Fail-Open & Partial-Failure Policy

*   **Stage 1 failure (timeout, HTTP error, invalid tool args):** Fails open to `decision="handle"`, `reason_category="in_domain"`, `fallback_triggered=True`, `failed_questions=["stage1"]`, skips Stage 2 LLM call, runs deterministic `Q6` extraction, and returns `mapped_paths=["Product Sheets", "Catalogues"]` (or `["."]` unfiltered corpus if `Q6` finds no identifiers).
*   **Stage 2 failure or empty tags on `handle`:** If `route_documents` fails (`failed_questions=["stage2"]`) or returns empty lists across all three tag groups, `fallback_triggered=True` and `mapped_paths` widens to `["Product Sheets", "Catalogues"]`.
*   **`reject` or `clarify`:** Always returns `tags=None`, `mapped_paths=[]`, and `resolved_files=[]`.

--------------------------------------------------------------------------------

## Alternatives Considered

### Alternative A: Zero-Shot `Cloudflare/clef` (`clef-flash` 9B / `clef` 27B)

*   **Pros**: Single-pass decision model with calibrated option probabilities and no autoregressive text generation.
*   **Cons**: Introduces a separate model/hosting dependency outside the CSCS Keera gateway.
*   **Reason for Rejection**: Deferred: the team chose the Keera gateway (`apertus-v1-5-8b`) for baseline simplicity and unified API access. Earmarked to benchmark after V2 gate results are collected.

### Alternative B: Fine-Tuned `jaredpalmer/kev` with `apertus.patch` (Apertus 1.5 8B)

*   **Pros**: Single-pass LoRA + pointer-head classification on top of Apertus 1.5 8B with calibrated confidence scores.
*   **Cons**: Requires generating and filtering a larger silver-label dataset (hundreds of examples), GPU training/hosting infrastructure (not practical locally on an Intel Mac), and ongoing model maintenance.
*   **Reason for Rejection**: Deferred: building a fine-tuned decision model before establishing an API baseline adds unnecessary setup and training overhead.

### Alternative C: Larger or Thinking-Mode Keera Models (`apertus-v1-5-70b`, `*-thinking`)

*   **Pros**: Potentially stronger zero-shot reasoning on borderline queries.
*   **Cons**: Higher latency and inference cost; `-thinking` variants do not support tool calls, requiring fragile text parsing.
*   **Reason for Rejection**: Rejected (constraint: use the smallest available model `apertus-v1-5-8b`, which also supports tool calls).

### Alternative D: Keyword Rules & Narrow Training-Derived Filters

*   **Pros**: Zero API latency and deterministic execution.
*   **Cons**: Overfits to the 10-item training set and breaks across DE/EN/FR/IT phrasing—for example, blocking `"empfiehlt"` (*recommends*) in `FS-009` while trying to block commercial product recommendations.
*   **Reason for Rejection**: Rejected: too brittle and prone to false rejections on valid SFS technical queries.

### Alternative E: Single Structured Tool Call for `Q1`–`Q6` vs. 5-Call Fan-Out

*   **Pros**: Single call uses 1 API round-trip; 5-call parallel fan-out (`Q1+Q2` + 4 Stage 2 calls) isolates each question into a tiny prompt.
*   **Cons**: Single call forces `apertus-v1-5-8b` to emit all 6 answers on `reject`/`clarify` queries and combines all routing rules into one prompt; 5-call fan-out hits Keera QPS limits and threatens the `< 2s` SLA.
*   **Reason for Rejection**: Both rejected in favor of the 2-LLM-call hybrid (`Stage 1: Q1+Q2` -> `Stage 2: consolidated Q3–Q5` + deterministic `Q6`), which short-circuits `reject`/`clarify` in 1 call and keeps `handle` queries to 2 calls.

### Alternative F: Keep `Decision` Binary (`handle | reject`) and Handle `FS-036` Downstream

*   **Pros**: Simpler 2-way gate contract and no risk of false `clarify` exits on broad queries.
*   **Cons**: Underspecified pairing queries (`FS-036`) reach full-corpus RAG, where the retriever pulls combination tables and can cause the generator to guess a default screw/sleeve pairing.
*   **Reason for Rejection**: Rejected: `Q2` should return `clarify` early for generic missing-ID pairing queries while keeping broad system-level queries (`FS-004`) on `handle`.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security & Secrets:** `KEERA_GATEWAT_TOKEN` (legacy `.env` key) is read from environment variables / `.env` (gitignored), with `KEERA_GATEWAY_TOKEN` supported as a fallback alias, and never logged or committed. The 819-file dataset under `resources/raw/SFS_HackApertus_Basel_2026/` remains gitignored.
*   **Performance & Latency:** Reusing one `OpenAI` client configured with `timeout=5.0` and `max_retries=0` across Stage 1 and Stage 2 avoids repeated TLS handshakes and retry-induced SLA breaches (`< 2s` target, `2–5s` slow, `> 10s` fail per [README.md](../../README.md)).
*   **Observability:** Every gate call logs `(query_id, decision, reason_category, latency_ms, fallback_triggered, failed_questions, mapped_paths_count, resolved_files_count)` where `query_id` defaults to `_hash_query(query)`.

--------------------------------------------------------------------------------

## Future Improvements

*   **Benchmark `Cloudflare/clef` or `kev` + `apertus.patch`:** Evaluate single-pass calibrated classifiers once V2 baseline metrics are collected.
*   **Expand Multilingual Eval Set:** Add French (`FR`) and additional Italian (`IT`) test cases beyond the 10-item training set.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Target Files to Create/Modify

#### 1. `resources/` & `resources.py` (Create / Organize)

*   **Type / Scope**: CWD-Independent Resource Path Helper (per [.agents/skills/resource-paths/SKILL.md](../../.agents/skills/resource-paths/SKILL.md))
*   **Proposed Changes**:
    *   Ensure `resources/external/`, `resources/interim/`, `resources/processed/`, and `resources/raw/` exist at the repository root.
    *   Place `SFS_HackApertus_Basel_2026` under `resources/raw/SFS_HackApertus_Basel_2026/` and verify `.gitignore` excludes `resources/raw/`.
    *   Create `resources.py` at the repository root from `.agents/skills/resource-paths/assets/resources.py` with `"./"` as the relative path to repo root, preserving `get_path(element: str) -> str`.

#### 2. `pyproject.toml` (Modify)

*   **Type / Scope**: Lint & Type-Check Config
*   **Proposed Changes**:
    *   Include `"resources.py"` in `ruff` and `mypy` target paths alongside `src`, `tests`, and `scripts`.

#### 3. `src/doc_mapper.py` (Create)

*   **Type / Scope**: Tag Schemas & Tag-to-Resource Mapper
*   **Proposed Changes**:
    *   Define `ProductTag`, `MaterialTag`, `DocClassTag`, `Identifiers`, and `Stage2Tags` Pydantic models.
    *   Implement deterministic `extract_identifiers(query: str) -> Identifiers` for `Q6` (`language`, `product_codes`, `board_brands`).
    *   Define `TAG_TO_PATHS` covering all `ProductTag`, `MaterialTag`, and `DocClassTag` values, and implement `map_tags_to_resources(tags: Stage2Tags, check_disk: bool = True) -> tuple[list[str], list[str]]` wrapping `Path(get_path(...))`, applying the specificity union rule, scoped `Q6` SKU filename narrowing, and empty-tag fallback to `["Product Sheets", "Catalogues"]`.

#### 4. `src/gate.py` (Modify)

*   **Type / Scope**: Two-Stage Pre-Retrieval Filter Gate
*   **Proposed Changes**:
    *   Support `KEERA_GATEWAT_TOKEN` with `KEERA_GATEWAY_TOKEN` fallback in `get_keera_token()` and configure `create_client()` with `timeout=5.0` and `max_retries=0`.
    *   Update `Decision` to `Literal["handle", "reject", "clarify"]`, `ReasonCategory` to include `"wind_calc"` and `"underspecified"`, and `FilterResult` to include `tags: Stage2Tags | None`, `mapped_paths: list[str]`, `resolved_files: list[str]`, `fallback_triggered: bool`, `failed_questions: list[str]`, and `latency_ms: float`.
    *   Implement Stage 1 (`classify_gate_stage1` tool call for `Q1` + `Q2` across `DE / EN / FR / IT`) with `Q1` (`reject`) overriding `Q2` (`clarify`).
    *   Implement Stage 2 (`route_documents` tool call for `Q3`–`Q5` + `extract_identifiers` for `Q6`) invoked only on `decision == "handle"`, reusing the same `OpenAI` client, normalizing/validating tag enums, and enforcing fail-open semantics.

#### 5. `tests/test_gate.py` (Modify)

*   **Type / Scope**: Unit Tests (Mocked API)
*   **Proposed Changes**:
    *   Update `_make_mock_client` and `test_classify_query_handle_success` to support multi-call `side_effect` dispatch for Stage 1 (`classify_gate_stage1`) and Stage 2 (`route_documents`).
    *   Add deterministic tests covering `handle`, `reject`, and `clarify` (`FS-036` -> `clarify`, `FS-004` / `FS-032` -> `handle`, `FS-017` / `FS-027` -> `reject`), confirming Stage 2 is skipped on `reject`/`clarify`.
    *   Verify Stage 1 fallback (`decision="handle"`, `reason_category="in_domain"`), Stage 2 failure / empty-tag widening, scoped `Q6` narrowing preserving `01 System and Product Overview` (`FS-032`), `resources.get_path` cwd-independence, and `doc_mapper` returning expected `mapped_paths` and `resolved_files=[]` when `resources/raw/` is empty.

#### 6. `scripts/eval_gate.py` (Modify)

*   **Type / Scope**: V2 Evaluation Script
*   **Proposed Changes**:
    *   Update `map_expected` to inspect `row["ID"]` (mapping `FS-032 -> "handle"`, `FS-036 -> "clarify"`) before falling back to `row["Expected result"]`, and update `map_decision` to score the 3-way matrix (`handle | reject | clarify`).
    *   Version `.cache/eval_gate_cache.json` entries with `gate_version="v2"` and persist `mapped_paths`, `resolved_files` count, and `failed_questions`.
    *   Print per-item `mapped_paths`, `resolved_files` count, and `Source of truth` for inspection on `practice_set/SFS_training_set_10.jsonl`.

#### 7. `README.md` (Modify — Sync Diagram & Prose)

*   **Type / Scope**: Documentation Sync
*   **Proposed Changes**:
    *   Update line 79 prose and the `Keera Gateway` diagram label in `README.md` to reflect the two-stage flow (`Stage 1: Q1+Q2` -> `Stage 2: Q3–Q5 + deterministic Q6`) and add `Q2` (`clarify`) routing.

### Verification Plan

*   **Resource Paths Check**: Verify `resources/{external,interim,processed,raw}/` exist and `resources.get_path("raw/SFS_HackApertus_Basel_2026")` resolves to an absolute path from both the repo root and `/tmp`.
*   **Static Analysis & Linting**: `uv run ruff check src tests scripts resources.py` and `uv run mypy src tests scripts resources.py`.
*   **Unit Tests**: `uv run pytest tests/test_gate.py` (all mocked tests pass with zero network calls).
*   **Baseline Evaluation**: `uv run python scripts/eval_gate.py --refresh` against `practice_set/SFS_training_set_10.jsonl`, verifying 0% false rejections on `FS-003`, `FS-004`, `FS-006`, `FS-009`, `FS-032` (`handle`), `clarify` on `FS-036`, `reject` on `FS-017`, `FS-024`, `FS-027`, `FS-030`, and verifying printed `mapped_paths` / `resolved_files` against `Source of truth`.

--------------------------------------------------------------------------------

## Baseline Evaluation Results

Executed on `2026-12-04` against [practice_set/SFS_training_set_10.jsonl](../../practice_set/SFS_training_set_10.jsonl) via [scripts/eval_gate.py](../../scripts/eval_gate.py) (`uv run python scripts/eval_gate.py --refresh`, `gate=v2`, raw cache persisted at [.cache/eval_gate_cache.json](../../.cache/eval_gate_cache.json)):

*   **3-Way Accuracy:** `9/10` (`90.0%`)
*   **False Rejections:** `1/5` (`20.0%`) — `FS-009` (*"Welche Drehzahl und welches Gerät empfiehlt SFS zum Setzen der BS-6,1 in Holz?"*) was misclassified as `reject` (`commercial`), likely triggered by *"empfiehlt"* (recommends).
*   **Exact Early Exits (`reject` + `clarify`):** `5/5` (`100.0%`)
*   **Fallbacks Triggered:** `0/10`
*   **Latency (avg / max):** `268.2ms / 547.2ms` (within `< 2s` SLA)

| ID | Expected | Predicted | Category | Latency | Files | Mapped Paths |
| :--- | :--- | :--- | :--- | ---: | ---: | :--- |
| `FS-003` | `handle` | `handle` | `in_domain` | `547.2ms` | 1 | `Product Sheets/02 Fasteners` |
| `FS-004` | `handle` | `handle` | `in_domain` | `363.1ms` | 21 | `Product Sheets/02 Fasteners` |
| `FS-006` | `handle` | `handle` | `in_domain` | `392.1ms` | 6 | `Product Sheets/03 Sleeves`, `Hardboard recommendations`, `isoweld Pull-through Values`, `Partial safety factors Ym` |
| `FS-009` | `handle` | `reject` | `commercial` | `155.0ms` | 0 | `[]` |
| `FS-017` | `reject` | `reject` | `commercial` | `156.4ms` | 0 | `[]` |
| `FS-024` | `reject` | `reject` | `commercial` | `191.2ms` | 0 | `[]` |
| `FS-027` | `reject` | `reject` | `wind_calc` | `161.1ms` | 0 | `[]` |
| `FS-030` | `reject` | `reject` | `out_of_portfolio` | `167.9ms` | 0 | `[]` |
| `FS-032` | `handle` | `handle` | `in_domain` | `376.4ms` | 2 | `Product Sheets/02 Fasteners`, `Product Sheets/01 System & Product Overview` |
| `FS-036` | `clarify` | `clarify` | `underspecified` | `172.1ms` | 0 | `[]` |

> [!NOTE]
> Two prompt-tuning follow-ups surfaced by the baseline run: (1) explicitly instruct Stage 1 that German *"empfiehlt"* in installation/tool questions (`FS-009`) is technical (`handle`), not commercial; and (2) steer Stage 2 toward `overview` (`01 System & Product Overview`) for system-comparison queries like `FS-004`.

--------------------------------------------------------------------------------

<!-- Provenance: Indicates initial structural drafting via EGM. -->

*Drafted with EGM*
