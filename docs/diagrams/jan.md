# Pre-Retrieval Scope Gating and Soft-Boosted BM25 — Jan

| Field | Value |
| --- | --- |
| **Status** | Implemented |
| **Source** | [src/kev_gate.py](../../src/kev_gate.py), [src/doc_mapper.py](../../src/doc_mapper.py), [src/rag.py](../../src/rag.py), [kev_evaluation.md](../../kev_evaluation.md) |
| **Watched paths** | `src/kev_gate.py`, `src/doc_mapper.py`, `src/rag.py`, `kev_evaluation.md` |
| **Last verified** | `16bef2f25aabe5ad8104e0e27affec0c6e2c620e` (2026-12-05) |
| **Benchmark** | `product_questions.jsonl` (`34` q): `25/34` (`73.5%`), `Recall@5 27/27`, `MRR 0.932`, `1.17 s` median; `10/10` on both SFS practice sets; `95.7%` gate accuracy (`0.027` ECE) on `dev.jsonl` (`191` q) |

```mermaid
flowchart LR
    subgraph Legend["Legend"]
        direction TB
        L1["Implemented"]
        L2["Alternative<br/>To validate"]
    end

    subgraph Offline["Offline chunking"]
        direction LR
        O1["12 SFS PDF folders<br/>19,495 chunks"] --> O2["BM25 token index<br/>and exact IDs"]
    end

    subgraph Gate["Pre-retrieval scope gate"]
        direction LR
        G1["Fine-tuned 8B<br/>scope classifier"] -->|"out of scope"| G2["Early refusal<br/>or clarification"]
        G1 -->|"technical"| G3["Directory and SKU<br/>soft-boost weights"]
    end

    subgraph Retrieval["Boosted retrieval and answer"]
        direction LR
        R1["BM25 search with<br/>unit and ID boost"] --> R2["Top 5 cited<br/>PDF chunks"]
        R2 --> R3["Apertus 1.5 8B<br/>cited answer"]
    end

    Q["User question"] --> G1
    O2 -.-> R1
    G3 --> R1
    A1["Keera gateway<br/>baseline gate"] -.->|"alternative"| G1

    style Legend fill:#ffffff,stroke:#111827,color:#111827
    style L1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style L2 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style Offline fill:#f9fafb,stroke:#374151,color:#111827
    style Gate fill:#f9fafb,stroke:#374151,color:#111827
    style Retrieval fill:#f9fafb,stroke:#374151,color:#111827
    style Q fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style O1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style O2 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style G1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style G2 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style G3 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style R1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style R2 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style R3 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style A1 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
```

## Component Key

- **Fine-tuned 8B scope classifier:** `src/kev_gate.py` calls `kev.serve` (`/v1/systemone`) to score 6 intent categories and 15 product/document scope predicates in one pass.
- **Directory and SKU soft-boost weights:** `src/doc_mapper.py` maps positive scope predicates to SFS folder multipliers (`alpha = 2.0`), restricting per-SKU boosts to extracted product codes.
- **BM25 search with unit and ID boost:** `src/rag.py` indexes PDFs into overlapping `1200`-char chunks, boosts exact 6–7 digit material numbers and `mm`/`cm` variants, and sends top 5 chunks to `apertus-v1-5-8b`.
