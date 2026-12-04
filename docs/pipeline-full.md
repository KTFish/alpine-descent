# The pipeline, step by step

**As of:** `feat/core-pipeline` at `f2213dc` (4 Dec, 18:51). Latest full run **C12: +34.0 points, 26 false positives** on 231 questions (median answer time 0.72 s).
Numbers and reasons: [decisions.md](decisions.md), [experiments.md](experiments.md). Target design and score history: [architecture-final.md](architecture-final.md).

Read it in this order: the **overview** first, then zoom into one part at a time.
Colours: **red** = built and running · **grey dashed** = switched off or an experiment.

---

## 0. Overview: one question, start to finish

```mermaid
flowchart LR
    Q["Question"] --> N["1 · Normalise<br/>language, codes, slots"]
    N --> G["2 · Gates<br/>4 checks at once"]
    G --> R{"3 · Router"}
    R -- "lookup" --> A["Path A<br/>answer from SQL table"]
    R -- "everything else" --> B["Path B<br/>search pages,<br/>Apertus writes claims"]
    R -- "refuse / ask" --> C["Path C<br/>fixed text"]
    A --> V["4 · Verify<br/>check every claim"]
    B --> V
    V --> O["5 · Answer<br/>citations + KI Konfidenz"]
    C --> O
    DB[("Offline database<br/>built once")] -.-> G
    DB -.-> A
    DB -.-> B

    classDef impl fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    classDef store fill:#ffffff,stroke:#111827,stroke-width:2px,color:#111827
    class Q,N,G,R,A,B,C,V,O impl
    class DB store
```

| Path | When | Time (C12, p50 / p95) | Who writes the facts |
|---|---|---|---|
| **A · SQL** | lookups: trap lengths, material number, lengths, hardboard pre-drilling, sleeve selection, "is it still available?", "which warranty periods exist?" | 0.43 s / 1.2 s | nobody: copied from a checked table row |
| **B · RAG** | everything that is not a lookup and not refused | 1.9 s / 3.7 s | Apertus-8B, then checked claim by claim |
| **C · fixed text** | price, wind-load, other makers' products, off-topic, small talk, missing input | 0.4–1.0 s | nobody: reviewed text in 4 languages |

---

## Part 1 · Offline: preparing the documents (once)

```mermaid
flowchart LR
    F["819 SFS files"] --> D["Classify each file<br/>type, date, version,<br/>replaced by?"]
    D --> P["Text of every page<br/>+ header: doc, page, date"]
    P --> T["Read tables<br/>into fact tables"]
    T --> V["Validate rows<br/>bad rows flagged"]
    P --> DB[("SQLite database")]
    V --> DB
    S["Product changes<br/>(old → new)"] --> DB
    DB -.-> E[("Embeddings<br/>cut: made it worse")]

    classDef impl fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    classDef alt fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    classDef store fill:#ffffff,stroke:#111827,stroke-width:2px,color:#111827
    class F,D,P,T,V,S impl
    class DB store
    class E alt
```

| Box | File | Detail |
|---|---|---|
| Classify | `ingest/doc_rules.py` | family (product sheet, ETA, DoP, warranty, FR Info…), role (core, memo, cert…), language, version, date, `superseded_by`; photos without text are excluded |
| Page text | `ingest/build_pages.py` | PyMuPDF, one row per page, header `[doc \| page \| date]`, keyword index (FTS5 / BM25). Identical warranty templates are indexed once: 217 of 227 warranty files have no pages of their own (the warranty path reads their titles instead) |
| Fact tables | `ingest/tables.py` | 10 tables: lengths + material numbers, selection by build-up, hardboard pre-drilling, compatibility, DoP, warranty (product, period, fastener / sleeve / plate)… |
| Validate | `ingest/validate.py` | material number must have 6–7 digits, truncated values repaired or flagged `valid=0`, all logged |
| Product changes | `ingest/load_supersession.py` | 97 rows: old → new product (replace, prune, rename, value change), date, memo page, quote checked on the memo page |
| Embeddings | `retrieval/dense.py` | bge-m3; run C5 scored −33 with them vs −8 without → cut (`use_dense = False`) |

---

## Part 2 · Gates: four checks at the same time

```mermaid
flowchart LR
    N["Normalised<br/>question"] --> G1["G1 · keyword rules<br/>price, EAN, wind-load,<br/>small talk…"]
    N --> G2["G2 · SQL premise<br/>does the product exist?"]
    N --> G3["G3 · Apertus-70B<br/>what kind of question?<br/>is it vague?"]
    N --> G4["G4 · slot rules<br/>is an input missing?"]
    G1 --> R{"Router"}
    G2 --> R
    G3 --> R
    G4 --> R
    N -.-> J["Jan's gate<br/>logged only"]

    classDef impl fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    classDef alt fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    class N,G1,G2,G3,G4,R impl
    class J alt
```

| Gate | How | Result |
|---|---|---|
| **G1** rules | regex. *Hard* words (price, EAN, currency) refuse alone; *soft* words (lieferbar, order, stock) refuse only if G3 agrees. Greetings, "what can you do?", "do you remember…?" without any roofing word get a help text | a refusal category, a help text, or nothing |
| **G2** premise | SQL lookup of every product code | exists / "not found" / "does not exist" (only if the table is fully validated and the code is on no page); also the supersession rows for the codes |
| **G3** router | Apertus-70B, 4 one-letter questions in parallel: category (asked twice, letters reversed), question type, vague? | refuses only at p ≥ 0.90; **0 of 231 answerable questions refused** |
| **G4** slots | plain rules | which input is missing: product, substrate, board, build-up (CL, also "200er Aufbau") |

All four together: 432 ms at p50, 1.3 s at p95 (C12).

---

## Part 3 · Router: the first matching rule wins

```mermaid
flowchart TD
    R{"Router<br/>checks rules 1 → 15"} --> A0["Path A · SQL<br/>rules 1, 2<br/>availability, warranty"]
    R --> C1["Refuse / help text<br/>rules 3–5, 15"]
    R --> A1["Path A · SQL<br/>rules 6, 7, 9, 10, 11"]
    R --> C2["Ask back<br/>rules 8, 12, 13, 14"]
    R --> B1["Path B · RAG<br/>no rule matched"]

    classDef impl fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    class R,A0,C1,A1,C2,B1 impl
```

| # | If… | Then |
|---|---|---|
| 1 | asks "still available / still sold / c'è ancora?" and a supersession row exists for the product, or names a renamed old product ("SPIKE twister"); not on a hard G1 hit | **A**: "No, replaced by … since …" / "discontinued since …" / "now called …", FR Info cited (`paths/availability.py`) |
| 2 | warranty question naming a product that has warranty files, no G1 hit, no conditions asked (sea, humidity, claims) | **A**: the periods that exist ("10 and 15 years"), each file cited; sleeves and plates add "the period follows the fastener" (`paths/warranty.py`) |
| 3 | hard rule word, or soft word that G3 confirms | refuse with a pointer (web shop, Roof Calculator…); small talk gets a help text |
| 4 | no roofing word at all, and G3 doesn't see a technical question | refuse: off-topic |
| 5 | G3 is ≥ 90% sure: commercial, calculation or other maker | refuse with a pointer |
| 6 | G2 found a product or length that doesn't exist | **A**: say so, list the real lengths |
| 7 | a material number is in the question | **A**: look up the row |
| 8 | "does X fit Y?" but fewer than 2 product codes, and no substrate | ask for both codes |
| 9 | "which lengths exist?" for a known product | **A**: range from the table |
| 10 | hardboard pre-drilling question | **A**: pre-drilling table |
| 11 | selection question with a substrate | **A**: selection table by build-up |
| 12 | selection question with no substrate, no board and no build-up | ask for substrate + build-up |
| 13 | G3 says the question is vague ("can I use this on wood?") | ask which product |
| 14 | warranty + "how long?" but no product | ask which product (periods differ: 10 / 15 / 20 years) |
| 15 | G3 is down and both 8B gates say off-topic | refuse: off-topic |
| — | nothing matched | **B**: RAG |

After verification, a sizing question without a build-up ("Länge für mein Dach?") gets "build-up thickness (CL)?" appended.

---

## Part 4 · Path B (RAG): find pages, write claims

```mermaid
flowchart LR
    Q["Question"] --> L1["Product pages<br/>weight 3"]
    Q --> L2["Keyword search<br/>question"]
    Q --> L3["Keyword search<br/>English rewrite"]
    Q --> L4["ETA / DoP / warranty<br/>documents, weight 2<br/>(if asked + product named)"]
    L1 --> M["Merge (RRF)<br/>old docs × 0.3"]
    L2 --> M
    L3 --> M
    L4 --> M
    M --> X["Reranker<br/>GPU service, off"]
    X --> T["Top 8 pages"]
    T --> W["Apertus-8B<br/>writes claims<br/>with quotes"]

    classDef impl fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    classDef alt fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    class Q,L1,L2,L3,L4,M,T,W impl
    class X alt
```

| Step | Detail |
|---|---|
| Product pages | pages that print the product code from the question; its own product sheet comes first |
| Keyword search | BM25 over all pages, once on the question (+ glossary words), once on an English rewrite by Apertus-8B (product sheets are mostly English) |
| ETA / DoP / warranty | only when the question asks for such a document **and** names a product: pages of that product's ETA / DoP / warranty (matched by title), then keyword search inside that document type and the FR Info memos. Pages of the asked type get the full role prior. Offline: right page in the top 8 for 55 of 69 answerable RAG questions instead of 46 |
| Merge | Reciprocal Rank Fusion: `Σ weight / (60 + rank)`, × document role (core 1.0 … low 0.35), × 0.3 if a newer document replaces it |
| Speed | all of retrieval: 4 ms at p50 (SQLite FTS5). Starting it early, during the gates, would save nothing |
| Reranker | bge-reranker-v2-m3 would reorder the shortlist; off until a GPU service is measured |
| Writer | Apertus-8B returns JSON: up to 6 claims, each with an evidence id and a verbatim quote (≤ 100 characters), plus "answerable: yes / partial / no". 800 ms at p50. The 70B would be too slow (~10 tokens/s). Broken JSON (~9% of calls) becomes "not documented": repairing it (`json_repair`) is built but off, because in C10 it produced 3 false positives |
| **To build** | newest-wins as a *filter* within a document family; a "weak evidence → not documented" threshold once the reranker runs |

Of 104 questions that reached the writer in C12, 29 ended as an answer. Most remaining needless refusals are here.

---

## Part 5 · Verify and answer

```mermaid
flowchart LR
    CL["Claims"] --> Q1["Quote on the<br/>cited page?"]
    Q1 --> Q2["Every number<br/>on the page?"]
    Q2 --> Q3["Right product,<br/>board, build-up?"]
    Q3 --> Q4["Apertus-70B:<br/>supported?<br/>answers the question?"]
    Q4 --> K{"Keep or drop"}
    K -- "none left" --> ND["Not documented"]
    K -- "kept" --> TR["Translate into<br/>the user's language"]
    TR --> CF["Confidence<br/>Hoch / Mittel / Niedrig"]
    ND --> CF
    CF --> OUT["Answer + citations<br/>final number check<br/>timestamps"]

    classDef impl fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    class CL,Q1,Q2,Q3,Q4,K,ND,TR,CF,OUT impl
```

| Step | Detail |
|---|---|
| Quote check | fuzzy match ≥ 0.75 against the cited page (code, no model) |
| Number check | every number and product code in the claim must be on the cited page (code, no model). SQL answers get only this check |
| Wrong product / board / build-up | code, no model: the claim names a near-miss code (TIA-T25 vs TI-T25), is about another product's sheet, another board (Powerpanel vs Aquapanel), or a CL range that doesn't contain the asked build-up → dropped |
| Support + relevance | Apertus-70B, two one-letter questions per claim in parallel: does the page support the claim (drop below 0.35, "high" at 0.85)? Does the claim answer the question (drop below 0.25)? A failed support call drops the claim |
| Translate | kept claims are translated into the question's language, then numbers and support are checked again |
| Confidence | **Hoch**: everything kept, every score ≥ 0.85 · **Mittel**: an important claim was dropped, or a partial answer · **Niedrig**: not documented, or a clarifying question · refusals: Hoch (to confirm with Nick) |
| Final check | after the text is written, any number that isn't in the evidence turns the answer into "not documented" |
| Output | answer, sources, `started_at`, `finished_at`, `duration_s` measured for real |
| **To build** | drop claims that quote an outdated page |

---

## Running beside the pipeline (development only)

| What | Status |
|---|---|
| Eval: 231 questions (practice 20 + synthetic 211), 70B judge, scorer FP −3 / correct +1 / needless refusal −0.5 | built; C6 +17 → C9b +17.5 → **C12 +34.0 / 26 FP**. Runs vary by about ±3 FP on identical code |
| Chat UI with a live pipeline diagram (`server.py`, `web/index.html`) | built; shows the route and `path` (availability / warranty) per answer |
| Kev decision model: LoRA on Apertus-v1.5-8B, trained on HF Jobs | ties the 70B router; used only if it beats G3 on the 231 questions |
| Jan's V2 gate (on `main`) | not yet measured on the 231 questions |
