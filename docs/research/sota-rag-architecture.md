# SFS assistant: architecture

The full design of the SFS product-knowledge assistant: what it must do, how each stage works, what it returns, and in which order we build it. The papers behind the design choices are in [research-resources.md](research-resources.md). Terms are explained in the [glossary](#glossary) at the end.

## 1. Goal and hard rules

An Apertus chatbot that answers SFS flat-roof fastening questions from the 819 SFS documents, in DE/EN/FR/IT, with the document and page for every fact.

- **No false positives.** A wrong or invented answer is the worst outcome. If we're not sure: "not documented / not certain" plus where to look.
- **Don't refuse everything.** About half the practice questions expect no answer, the other half expect a real one.
- **Newest document wins** when documents disagree. Decided by code from dates and versions, not by the LLM.
- **Fast.** First visible progress within about 2 s; the full answer as fast as possible.
- **Every answer is a JSON** with the question, the answer, the citations, and two **real** timestamps: when the question arrived and when the answer was ready (§5).

## 2. Compute budget

| What | Where |
|---|---|
| All LLM work: gate, answer, judges | Apertus via the Keera gateway (`apertus-v1-5-8b`, `apertus-v1-5-70b`) |
| BGE-M3 embeddings, bge-reranker-v2-m3 | our GPU, max 12 GB VRAM. Together about 2–4 GB *(estimate)* |
| Ingest: PyMuPDF, python-docx/pptx, openpyxl, Tesseract OCR; BM25 search, rule checks | CPU |
| Docling (only for tables that fail the check) | our GPU or CPU |
| Backup | $10 Hugging Face credits, e.g. a GPU endpoint if our GPU machine isn't available. Turn it off after use. |

Run the pitch batch on the GPU machine that holds the indexes: reranking on CPU is slow.

## 3. Pipeline

```mermaid
flowchart TB
  subgraph OFF["Offline, once"]
    F["Stage 1: SFS files"] --> P["Stage 2 Ingest: dedup, metadata,<br/>parse per file type"]
    P --> CH["Chunks: text per page,<br/>table rows, whole tables"]
    P --> MD["Documents registry<br/>family, date, version, is_latest"]
    CH --> PR[("Products + aliases, codes.py")]
    CH --> IDX["Index build"]
    IDX --> IX1[("BM25 index")]
    IDX --> IX2[("BGE-M3 vector index")]
  end

  Q["Question<br/>timestamp: question_received_at"] --> RU{"Gate rules<br/>price, EAN, wind design"}
  RU -- "rule hit" --> R1["Fixed reply + pointer"]
  RU -- "no hit" --> GM["Gate model: Apertus-8B<br/>intent, in scope?<br/>+ codes.py match"]
  GM --> GD{"Gate decision"}
  GD -- "clearly out of scope" --> R1
  GD -- "product meant but not named,<br/>or several candidate codes" --> R2["Clarifying question"]
  GD -- "everything else" --> NW

  Q --> RET["Stage 4 Retrieval, runs at the same time as the gate<br/>BM25 + product codes + BGE-M3, merged, rerank top 20"]
  RET --> NW["Newest wins, within the same document family"]
  NW --> SUF{"Evidence strong enough?"}
  SUF -- "no" --> R3["Not documented + where to look"]
  SUF -- "yes" --> GEN["Stage 5 Generation: Apertus-70B<br/>claims, each with its quotes"]
  GEN --> RC["Rule checks in code"]
  RC --> J["3 Apertus-70B judges in parallel<br/>grounding, applicability, completeness"]
  J --> DEC{"Any claim left?"}
  DEC -- "no" --> R3
  DEC -- "yes" --> R4["Answer + citations<br/>+ follow-up question if needed + KI Konfidenz"]

  R1 --> OUT["Answer JSON<br/>timestamp: answered_at"]
  R2 --> OUT
  R3 --> OUT
  R4 --> OUT

  IX1 -.-> RET
  IX2 -.-> RET
  PR -.-> RET
  PR -.-> GM
  MD -.-> NW
```

**Time per answer** *(estimates, measure first, see build step 0)*:

| Path | LLM calls | Time |
|---|---|---|
| Rule hit | none | under 0.1 s |
| Gate refuses or asks back | 1× 8B | 0.3–0.6 s |
| Weak evidence, "not documented" | 1× 8B (search runs in parallel) | 0.3–0.7 s |
| Full answer | 1× 8B ‖ search → 1× 70B → 3× 70B in parallel | 2–4 s |

## 4. Stages

### Stage 1: Sources

| Folder | Files | Priority |
|---|---|---|
| Catalogues, Product Sheets, FR Infos, Hardboard recommendations | 3 + 57 + ~230 + 4 | **1**: nearly every practice question cites these |
| DoPs, isoweld Pull-through Values (XLSX), Roof Calculator, contact sheet | 101 + 1 + 2 | 2 |
| Warranties, ETA, EPDs, FM CoC, other | ~260 | 3: little value for product questions |
| FR Images (JPG) | 67 | 2: file names list substrate + products (`AI_Steel_FI-P-16,0_FI-R-20_BS-6,1_high.jpg`), so we can show the matching image without a vision model |

Get priority 1 working end to end first, then parse the rest in the background. Never commit the documents, extracted text or indexes (SFS terms).

### Stage 2: Ingest and preprocess

Output: one SQLite file, `index/sfs.sqlite` (gitignored), with three tables: `documents`, `chunks`, `products`.

```mermaid
flowchart LR
  F["SFS files<br/>(SFS_DATA_DIR)"] --> H["Dedup<br/>sha256 exact copies<br/>DOCX skipped if same memo as PDF"]
  F --> M["Metadata from path + name<br/>type, date, version, language, codes<br/>fallback: first page, else null"]

  H --> T{"File type"}
  T -- "PDF" --> Y["PyMuPDF<br/>text per page + tables<br/>(Docling only if a table fails the check)"]
  T -- "PDF pages without text" --> O["Tesseract OCR, selective<br/>ETA + old-codes list<br/>others marked 'OCR pending'"]
  T -- "DOCX / PPTX" --> W["python-docx / python-pptx<br/>paragraph / slide"]
  T -- "XLSX" --> X["openpyxl<br/>sheet + row"]
  T -- "SRT (TXT duplicate skipped,<br/>no-narration skipped)" --> S["Transcript reader<br/>timestamp"]
  T -- "JPG" --> I["Name parser<br/>FR Images: substrate + codes<br/>FR Infos: folder topic"]

  Y --> E["Elements<br/>page / location, bbox"]
  O --> E
  W --> E
  X --> E
  S --> E

  E --> TB["Tables<br/>merged cell filled only if drawn<br/>else 'not stated'"]
  TB --> RW["One chunk per row<br/>with header"]
  TB --> WT["Whole table<br/>as one chunk"]
  E --> C["Text chunker<br/>~1000-1500 chars, never across a page<br/>+ metadata header"]

  CD["codes.py (shared)<br/>safe normalisation + alias table<br/>match: exact / candidates / none"]
  RW --> CD
  C --> CD
  CD --> P[("products + aliases<br/>master: Product Sheets<br/>+ DoP / catalogue codes")]

  M --> NW["Newest wins per document family<br/>family = document + language<br/>is_latest, superseded_by<br/>(old versions kept)"]
  NW --> G[("documents registry<br/>+ error log, OCR pending")]
  I --> G

  RW --> K[("chunks<br/>doc, page, kind, text, codes")]
  WT --> K
  C --> K

  K --> Q["Coverage check<br/>training + extra sets: must-haves on cited page<br/>+ 5-10 tables checked by eye"]

  subgraph DB["index/sfs.sqlite (gitignored)"]
    G
    K
    P
  end

  DB -.-> RAG["Stage 2b Index build<br/>BM25 + BGE-M3 embeddings"]
  CD -.-> RT["Gate<br/>candidates: clarifying question<br/>none: search anyway"]
```

1. **Dedup.** sha256 drops exact copies. The corpus has 61 file contents that appear more than once (e.g. FR Images copied again under `FR Infos/2022/2022_001`). A DOCX is skipped when the same memo exists as a PDF.
2. **Metadata from path and file name:** type, date, version, language, codes. If missing, take it from the first page; else store `null` and log it. FR Info dates come from the folder (`FR Infos/2022/2022_003 …`).
3. **Parse by file type:**
   - PDF: PyMuPDF, text per page plus tables. Docling only for tables that fail the check.
   - Scanned pages: Tesseract OCR only where it matters (ETA, old-codes list); others are marked "OCR pending".
   - DOCX / PPTX: python-docx / python-pptx (6 PPTX files, FR Infos 2016–2017).
   - XLSX: openpyxl, location = sheet + row.
   - SRT: transcript reader, location = timestamp. The TXT duplicates and videos without narration are skipped.
   - JPG: the file name gives substrate + codes (FR Images) or the topic (FR Infos folder).
   - Read and write all text as UTF-8. The Windows console prints `×` as `�`, but the extracted text is correct; check with `ascii(text)` when in doubt.
4. **Tables: never guess.** A merged cell is filled down only when the drawing shows the merge; otherwise the row says "not stated". Example: the BS-6,1 packaging unit (1000 / 500) is printed once per group of rows (FS-003).
5. **Chunks:**
   - one chunk per table row, with the column names: `BS-6,1×300 | Mat.-Nr. 2156413 | PU 500 | p. 2`;
   - the whole table as one chunk, for range questions ("up to which length?");
   - text chunks of ~1000–1500 characters, never across a page, each with a header: `[Product Sheet BS-6,1 | EN | V3.01 | p. 2]`.
6. **`codes.py`, shared by ingest and the gate:** one normaliser + alias table (`BS- 6,1`, `BS-6.1`, `BS 6,1` → `BS-6,1`). A lookup returns *exact*, *candidates* (several possible products) or *none*. The master list comes from the product sheets plus DoP and catalogue codes.
7. **Newest wins per document family:**
   - `family` = document + language, so a newer DE product sheet doesn't hide the EN one;
   - `is_latest` and `superseded_by` per document; old versions are kept, only filtered out at search time;
   - a document with a `null` date never wins against a dated version; it is logged for a hand check.
8. **Coverage check:** for every training and extra question, are the must-have facts found on the cited page? Plus 5–10 tables checked by eye. This tests ingest before any LLM is involved.

**Licence note:** PyMuPDF is AGPL. Fine for our open-source code; an SFS production version needs a commercial licence, or pdfplumber (MIT) instead.

### Stage 2b: Index build (offline, after ingest)

Turns the `chunks` table into the two search indexes. It is separate from ingest, so re-embedding never needs re-parsing, and a parser fix never forces a new embedding run unless the chunks changed.

```mermaid
flowchart LR
  K[("chunks table<br/>sfs.sqlite")] --> TX["Text to index:<br/>metadata header + chunk text"]
  TX --> TOK["BM25 tokenizer<br/>codes kept whole: BS-6,1, 2156413"]
  TOK --> B[("index/bm25/")]
  TX --> EMB["BGE-M3 on GPU, fp16<br/>batches of chunks"]
  EMB --> V[("index/vectors.npy<br/>1024 numbers per chunk<br/>+ chunk ids")]
```

1. **What gets indexed:** every chunk (text, table row, whole table) **with its metadata header**, e.g. `[Product Sheet BS-6,1 | EN | V3.01 | p. 2] BS-6,1×300 | Mat.-Nr. 2156413 | PU 500`. The header puts the product and document name into the vector and the BM25 words.
2. **BM25:** the tokenizer keeps product codes and material numbers as whole words and also splits them (`BS`, `6,1`, `300`), so both exact and partial matches work. Saved to `index/bm25/`.
3. **Embeddings:** BGE-M3 turns each chunk into 1024 numbers (normalised, so similarity is a simple dot product). Saved as one NumPy file with the matching chunk ids. That is enough for our size: even 100,000 chunks is about 200 MB in fp16, and searching it takes milliseconds. **No vector database is needed.**
4. **Old versions are indexed too.** `is_latest` is applied as a filter at search time, so changing which version is latest needs no re-embedding.
5. **At question time** only the question is embedded, with the same model and settings, and compared with all stored vectors (Stage 4).
6. Everything in `index/` is gitignored (SFS terms: no embeddings in the repo).

### Stage 3: Filter gate

The gate stops questions we should not answer, before the expensive part. **It refuses only when it is sure.** A wrong refusal here is final; a wrong pass is still caught later.

```mermaid
flowchart LR
  Q["Question"] --> RU{"Rules"}
  RU -- "price, EAN, web shop" --> T1["Shop reply"]
  RU -- "wind-load design" --> T2["Roof Calculator pointer"]
  RU -- "no hit" --> CM["codes.py match<br/>exact, candidates, none"]
  CM --> GM["Apertus-8B<br/>intent, in scope?"]
  GM --> GD{"Gate decision"}
  GD -- "clearly out of scope" --> OS["Fixed reply + pointer"]
  GD -- "several candidate codes" --> CL1["Which product do you mean?"]
  GD -- "product meant but not named" --> CL2["Clarifying question"]
  GD -- "everything else,<br/>also code match none" --> GO["Continue with the search results"]
```

1. **Rules (instant):**
   - price / EAN / GTIN / web-shop words in DE/EN/FR/IT → fixed reply: "not in the technical documents, see the web shop / SAP";
   - wind-load design questions → fixed reply pointing to the Roof Calculator.
2. **Gate model: one Apertus-8B call**, temperature 0, short JSON output:
   `{"lang":"de", "intent":"product_data|compatibility|length_selection|application|system_overview|out_of_scope", "out_of_scope_sure":false, "codes":["BS-6,1"], "substrate":"concrete"}`
   Use the instruct model: a base model is poor at following a JSON format.
3. **`codes.py` match** on the question (same code as in ingest):
   - *exact* → search is forced to include that product's chunks;
   - *candidates* → ask which product is meant;
   - *none* → **don't stop**. The code may be a typo or appear only in a catalogue. Search anyway; "not documented" only if search also finds nothing.
4. **Code decides from the gate output:**
   - `out_of_scope_sure` → fixed reply (e.g. FS-030, "does SFS supply insulation boards?");
   - the question points to a product without naming it ("our screw", "the sleeve"), and has no code, system or substrate to search on → clarifying question (FS-036);
   - **everything else goes on, including questions with missing details.** FS-029, FS-032 and FS-X01 need search first: the right reply is a documented answer, or a cited "not for concrete" / "not tested", plus a follow-up question if needed.
5. Bad JSON → one retry → pass the question on. Never refuse because the gate broke.

### Stage 4: Retrieval

Starts at the same moment as the gate call, using the raw question and the `codes.py` matches. If the gate refuses, the results are thrown away.

```mermaid
flowchart LR
  Q["Question + codes"] --> B["BM25"]
  Q --> K["Product-code match"]
  Q --> D["BGE-M3"]
  B --> F["RRF merge, top 20"]
  K --> F
  D --> F
  F --> RR["Rerank, keep 6-8"]
  RR --> NW["Newest wins<br/>is_latest, superseded_by"]
  NW --> SU{"Top score above threshold?"}
  SU -- "yes" --> GEN["To generation"]
  SU -- "no" --> AB["Not documented + where to look"]
```

1. **Three searches** (only over chunks of `is_latest` documents):
   - **BM25:** exact words and codes.
   - **Product-code match:** all chunks tagged with a code from the question.
   - **BGE-M3:** meaning and other languages, e.g. a French question finds a German page.
2. **Merge** the three lists with Reciprocal Rank Fusion (RRF, `score = Σ 1/(60 + rank)`), take the top 20.
3. **Rerank** the 20 with `bge-reranker-v2-m3` and keep the best 6–8. Put the strongest chunks first and last in the prompt.
4. **Newest wins, within a family only:**
   - older versions of the same `family` are already filtered out (`is_latest`);
   - an FR Info with `superseded_by` links → drop the chunks it replaces;
   - two different families that disagree (e.g. a product sheet and a DoP) → keep both and flag the conflict. The applicability judge and the confidence label take care of it.

   Dropped chunks go on a "superseded" list so the answer can say "replaced by FR_Info 2024_00x".
5. **Evidence check:** if the top reranker score is below a threshold, stop and reply "not documented" with the 3 best documents and pages to check. The threshold is set on the practice questions (§7).

### Stage 5: Generation with citations

```mermaid
flowchart LR
  EV["6-8 chunks"] --> GEN["5a Apertus-70B<br/>claims + quotes"]
  GEN --> RC["5b Rule checks"]
  RC --> J1["Grounding judge"]
  RC --> J2["Applicability judge"]
  RC --> J3["Completeness judge"]
  J1 --> AG{"5d Keep claim if rules,<br/>grounding and applicability pass"}
  J2 --> AG
  J3 --> AG
  AG --> OUT["5e Answer text, citations,<br/>follow-up question, KI Konfidenz"]
```

**5a. Generate (Apertus-70B), JSON:**
```json
{"sufficient": true,
 "claims": [{"text": "BS-6,1 is available from 35 mm to 300 mm.",
             "quotes": [{"chunk": "c_101", "quote": "BS-6,1×35"},
                        {"chunk": "c_118", "quote": "BS-6,1×300"}]}],
 "follow_up_question": null}
```
- Every claim carries **one or more verbatim quotes**. A range or a list can use several table rows or documents (FS-003, FS-X07).
- `sufficient: false` → reply "not documented" + where to look.
- The model never writes citation text; we build it from the chunk header: `(Flachdach-Katalog 2025, S. 192)`.
- Answer in the user's language; quotes stay in the source language.
- **"Doesn't exist" and "not for this substrate" are normal claims too.** They must quote the product-range row or the substrate list (FS-038, FS-032). Never conclude "doesn't exist" just because nothing was found.

**5b. Rule checks (code, instant).** A claim is dropped if:
- a quote is not found in its chunk (after normalizing spaces, hyphenation, ligatures);
- a number, product code or material number in the claim doesn't appear in any of its quotes;
- a quote comes from a superseded chunk.

The whole answer is blocked if it contains a price, EAN/GTIN or wind-load design value, or a product code that appears in none of the retrieved chunks.

**5c. Three Apertus-70B judges**, sent at the same time. One call per judge with all claims in it, temperature 0, verdicts as short JSON:

| Judge | Question | Catches |
|---|---|---|
| **Grounding** | Do the quotes say exactly this claim, with nothing added? | invented or stretched facts |
| **Applicability** | Are the quotes about the same product, substrate, membrane and system as the question? | right fact, wrong product, e.g. a steel-deck value used for concrete |
| **Completeness** | Do the claims answer the question? Is an input missing for an exact answer (e.g. build-up thickness)? If so, write the follow-up question. | half answers that look complete |

- A claim is kept only if it passes the rule checks, grounding **and** applicability.
- A judge that errors, times out or returns bad JSON counts as **fail**.
- Unsupported claims are dropped, the rest is kept. No claim left → "not documented" + where to look.
- The judges share Apertus's blind spots. That's why the rule checks run first: they don't depend on any LLM.

**5d. Decide and label:**

| Situation | Reply | KI Konfidenz |
|---|---|---|
| All claims kept, the question is answered, strong evidence, no conflict | answer (+ follow-up question if Completeness wrote one) | **Hoch** |
| Some claims dropped, a partial answer, a list that may be incomplete, or a conflict flagged | answer what is verified, say what is missing | **Mittel** |
| Weak evidence, `sufficient: false`, or no claim left | "not documented / not certain" + 3 documents and pages to check | **Niedrig** |
| Gate rule or gate refusal, clarifying question | fixed reply / question | ask SFS; use Niedrig until then |

The label comes from these checks. **Never from the model saying how sure it is**: LLMs are overconfident when asked.

**5e. Answer text** (same style as the SFS expert answers):
```
<answer with inline citations, e.g. (Flachdach-Katalog 2025, S. 192)>
<optional: "replaced by FR_Info 2024_00x">
<optional follow-up question, e.g. "What is the build-up thickness?">
KI Konfidenz: Hoch | Mittel | Niedrig        (EN: AI Confidence: High | Medium | Low)
```

**5f. Clickable citations.** Each citation gets a link `/pdf/{doc}#page=192&search=<quote>&phrase=true`. The PDF.js viewer opens that page and highlights the quote, with no extra code. If time allows: draw the exact PyMuPDF bbox over the page.

## 5. Output: the answer JSON

Every question, from the chat or from a batch file, produces exactly one JSON object. The UI renders it later; the batch runner writes a list of them to one file.

```json
{
  "id": "FS-003",
  "question": "Bis zu welcher Länge gibt es die BS-6,1 und welche Materialnummer hat die 300 mm?",
  "question_received_at": "2026-12-05T14:03:21.512+01:00",
  "answered_at": "2026-12-05T14:03:24.170+01:00",
  "duration_s": 2.658,
  "answer": "Die BS-6,1 gibt es von 35 mm bis 300 mm (Product Sheet BS-6,1, S. 2). BS-6,1×300 hat die Materialnummer 2156413 (Product Sheet BS-6,1, S. 2).\nKI Konfidenz: Hoch",
  "citations": [
    {
      "doc": "Product Sheet BS-6,1 | EN | V3.01",
      "file": "Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf",
      "page": 2,
      "location": null,
      "quote": "BS- 6,1×300 300 2156413",
      "url": "/pdf/BS-6.1_Product%20Sheet_EN_V3.01.pdf#page=2&search=2156413&phrase=true"
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `id` | the question ID from the batch file; `null` in the chat |
| `question` | the question exactly as received |
| `question_received_at` | when the question entered the pipeline, before the gate. ISO 8601 with time zone and milliseconds. |
| `answered_at` | when the final JSON was ready, after the decision step, before any UI rendering |
| `duration_s` | `answered_at − question_received_at`, measured with a monotonic clock (`time.perf_counter()`), so clock changes can't distort it |
| `answer` | the answer text of §5e, including the KI Konfidenz line |
| `citations` | one entry per cited source: document name, file path, page (`null` for non-PDF), `location` for non-PDF (XLSX sheet + row, DOCX section, transcript timestamp), the verbatim quote, and the highlight link |

**Timing rules:**
- Timestamps are taken by the code around the real pipeline call, never typed in or estimated. SFS reads the code.
- The batch runner answers questions **one after another**, so each duration is that question's own time, not time spent waiting in a queue.
- Refusals and clarifying questions get timestamps and an empty or short `citations` list like every other answer.

**Two front ends, one pipeline function:**
- **Chat UI:** streams progress steps right away ("Product code found: BS-6,1 → searching 3 documents → checking 4 claims …"), with the three judges ticking off. The answer JSON is the last event; the UI renders it.
- **Batch runner:** reads the questions file (xlsx / json / xml), calls the same pipeline function per question, writes one JSON file with the list of answer objects.

## 6. Build order

Pitch: **5 Dec, 15:00.** Every step ends with something that runs.

| Step | Build | Done when |
|---|---|---|
| **0** | A script timing one 8B call, one 70B call, and 4 calls at once on the gateway | we know the real latency and whether 3 parallel judges fit |
| **1** | Ingest priority-1 documents into `sfs.sqlite` (Stage 2, coverage check passes); index build (Stage 2b); RRF; reranker | the source page is in the top 8 for most of the 20 development questions |
| **2** | Gate rules + Apertus-8B gate; generation with quotes; rule checks; decision table; **answer JSON with real timestamps; batch runner** | the batch file runs on all 25 practice questions. **Minimum deliverable.** |
| **3** | The 3 judges; newest wins by family | the false-positive count on the practice set drops, the answer rate doesn't collapse |
| **4** | Chat UI with streaming steps, rendering the answer JSON, `#search` highlight links | demo works end to end |
| **5** | Parse priority 2–3 in the background; product images; exact box highlight; synthetic product-table questions for tuning thresholds | only if steps 0–4 are done |

**Not in this build:** page-image search (ColPali), late chunking, a GraphRAG / knowledge graph, agent loops, multi-sample confidence methods, other LLMs as judges, fine-tuning.

## 7. Evaluation

- **Data:** `SFS_training_set_10` + `SFS_extra_training_set_10` to build and tune. **`SFS_test_set_5` only for the final score.** Optional: questions generated from product-table rows ("Material number of BS-6,1×300?"), where the answer and page come straight from the row.
- **Metrics:**

  | Metric | How |
  |---|---|
  | **False-positive rate (headline)** | answered when SFS expects no answer, or any "Must not say" hit. Target 0. |
  | Decision accuracy | Answer / No answer / Clarifying question vs `Expected result` |
  | Must-have facts | numbers and codes checked by code; the rest by an Apertus judge |
  | Citation hit | right document + page vs `Source of truth` |
  | Retrieval recall@8 | source page in the top 8 before generation; tune this first |
  | Gate | in/out-of-scope F1, abstention rate, **wrongly refused answerable questions** |
  | Latency | p50 / p95 of `duration_s`, per path. Bands: under 2 s target, 2–5 s slow, over 10 s fail |
- **Check all 25 answers by hand** before the pitch. Apertus grading Apertus isn't proof; 25 is few enough to read.
- **Thresholds:** set the evidence threshold so that no practice question is answered wrongly. Say honestly in the pitch that 25 questions is a small sample.
- **For the "what worked" slide:** BM25 vs vectors vs both; with and without reranker; with and without judges (false positives vs answer rate vs time).

## 8. Open questions

1. Keera latency, concurrent-request limit and JSON reliability (build step 0).
2. Confidence label for refusals and clarifying questions: ask SFS.
3. Dates and families extracted wrongly → wrong "newest wins". Hand-check.
4. Can Apertus-8B run locally in 4-bit on our 12 GB GPU as a fallback? Unverified: the model cards need a login.

## Glossary

| Term | Meaning |
|---|---|
| RAG | Retrieval-augmented generation: search the documents first, then let the LLM answer only from what was found. |
| Apertus | The Swiss open LLM the challenge requires; 8B and 70B are model sizes (billions of parameters). |
| Keera gateway | The event's API that runs Apertus for us. |
| Open-weights | A model you can download and run yourself; the only kind allowed besides Apertus. |
| Chunk | A small piece of a document (paragraph, table part, table row) that search works with. |
| PyMuPDF | Python PDF library: text per page with positions (bbox) and table detection. Our main parser. |
| Docling | Open-source parser with a table-structure model; our fallback when a PyMuPDF table fails the check. |
| Tesseract OCR | Open-source text recognition for scanned pages that have no text layer. |
| sha256 dedup | A fingerprint of each file's bytes; two files with the same fingerprint are exact copies. |
| codes.py | Our shared code that normalises product codes and looks them up: exact, candidates or none. |
| is_latest | Flag on the newest document of each family; search only uses chunks from these documents. |
| Bounding box | The rectangle of a text block on a page; used to draw a highlight. |
| BM25 | Classic keyword search: ranks chunks by matching words; good for exact codes. |
| Embedding / vector | A list of numbers representing a text's meaning; similar texts get similar numbers. |
| BGE-M3 | Open multilingual embedding model; finds matches across languages. |
| RRF | Reciprocal Rank Fusion: merges several ranked result lists into one. |
| Reranker | A model that scores how well one chunk answers the question; more precise than the first search. |
| Top-k | The k best results kept at a step. |
| Gate | The first step: decides whether to refuse, ask back, or search. |
| Intent | The type of question: product data, compatibility, length selection, and so on. |
| Temperature 0 | Model setting for the most predictable output. |
| JSON | A fixed machine-readable format, so code can check the model's output. |
| ISO 8601 | The standard timestamp format, e.g. `2026-12-05T14:03:21.512+01:00`. |
| Monotonic clock | A timer that only moves forward; used for durations so clock changes can't distort them. |
| Claim | One factual statement in the answer, checked on its own. |
| Verbatim quote | The exact source text, character for character, that supports a claim. |
| Judge | An LLM call that checks one thing (e.g. "does the quote support the claim?") and answers yes/no. |
| Fail closed | If a check breaks, count it as failed, never as passed. |
| False positive | The bot answers, but wrongly or without support. The worst case. |
| False negative | The info exists, but the bot says it can't answer. |
| Document family | All versions of one document in one language (e.g. every EN version of Product Sheet BS-6,1); "newest wins" applies inside a family. |
| FR Info | SFS internal flat-roof memo, filed by year; can replace older information. |
| DoP | Declaration of Performance: EU document with a product's certified values. |
| Sleeve (Tülle) / stress plate (Lastverteilteller) | Plastic sleeve the fastener sits in / plate under the fastener head that spreads the load. |
| Substrate | What the fastener goes into: steel deck, concrete, timber, hardboard. |
| Build-up thickness | Thickness of the insulation + membrane layers; decides fastener and sleeve length. |
| PDF.js | The browser PDF viewer we use to open a page and highlight the quote. |
| Recall@8 | Share of questions where the right page is among the top 8 search results. |
| p50 / p95 | Median time / time that 95% of answers stay under. |
| KI Konfidenz | The Hoch / Mittel / Niedrig line under each answer, computed from our checks. |
