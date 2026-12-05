# Ingest: implementation plan

How we build [the ingest plan](ingest-plan.md), phase by phase. The rules, the patterns (P1–P17) and the database tables are defined there; this file says **in which order we build it, where it runs, and what we keep from each folder**. Every phase ends with something that runs.

## Overview

```mermaid
flowchart LR
  P0["Phase 0<br/>Setup"] --> P1["Phase 1<br/>Manifest<br/>(laptop, no AI)"]
  P1 --> P2["Phase 2<br/>Docling on the compute node"]
  P1 --> P3["Phase 3<br/>Other readers<br/>(laptop)"]
  P1 --> P5["Phase 5<br/>codes.py + product tables"]
  P2 --> P4["Phase 4<br/>Text pieces + cleaning"]
  P3 --> P4
  P4 --> P6["Phase 6<br/>Newest wins"]
  P5 --> P6
  P6 --> P7["Phase 7<br/>Checks + handover"]
```

Phases 2, 3 and 5 can run at the same time. While Docling runs on the compute node, the other readers and `codes.py` can be implemented in parallel.

## Before you start (a human does this)

| # | What | Why |
|---|---|---|
| 1 | The unzipped dataset at `resources/raw/SFS_HackApertus_Basel_2026/` (the folder with `DISCLAIMER_READ_FIRST.txt`; `resources/` is gitignored) | Same place the gate (`src/doc_mapper.py`) reads from, so ingest paths and gate paths match |
| 2 | Access to the 96 GB VRAM compute node with Python 3.12 and CUDA-enabled PyTorch | Runs the Docling layout and table models in phase 2 |
| 3 | The approved `index/manifest.csv`, its source PDFs at their original relative paths, and the prepared `index/model-cache/docling/models/` directory on the node | Supports offline parsing with the same checkpoints used in the laptop review |
| 4 | Agree with the RAG side which schema is the contract: this plan's tables, or the `docs`/`pages` schema in `feat/core-pipeline` (`src/sfs_assistant/ingest/schema.py`) | Two ingest schemas already exist; RAG must read what ingest writes |
| 5 | Name who does the hand checks: tables by eye (phase 2), `product_changes` rows (phase 5), the hand-check list (phase 6) | Codex can't judge a table against the page image |

## Rules for the implementer

- **Never commit** the SFS documents, extracted text, Docling JSON, the database or embeddings. Source documents live in the private corpus directory. Generated files stay under `index/` (gitignored), including on the compute node.
- **Never read** `practice_set/SFS_test_set_5.*`. Checks use the training and extra sets only.
- **No PyMuPDF** (AGPL). PDF page counts and character counts use `pypdf`; parsing uses Docling.
- Repo conventions: Python 3.12, `uv`, ruff + mypy strict (`make check`). New tests go in `tests/test_ingest_*.py` and must run **without** the SFS data (small fixtures, no real documents); `make test` only runs the gate tests, so run `uv run pytest tests/test_ingest_*.py` too.
- Resolve the corpus with `Path(get_path(CORPUS_ROOT_ELEMENT))`, using `get_path` from `resources.py` and `CORPUS_ROOT_ELEMENT` from `src/doc_mapper.py`. Read and write all text as UTF-8.
- Build on what `main` already has: `src/gate.py` (two-stage gate) and `src/doc_mapper.py` (tags → folders → files). Don't change their behaviour from the ingest side; report problems to the gate owner instead.
- Every phase writes a short numbers report to `index/reports/phase<N>.md` and is rerunnable: it skips work whose output already exists for the same file fingerprint.
- **Stop and ask a human** after the phase 2 small run for visual table review, when the corpus contradicts a rule, and when any `product_changes` row is ready for checking.

## Code layout

```
src/ingest/__init__.py
src/ingest/build.py        entry point: uv run python -m src.ingest.build --phase N (or all)
src/ingest/db.py           creates index/sfs.sqlite with the tables from the ingest plan
src/ingest/manifest.py     phase 1: fingerprints, keep rules per folder, metadata, page decisions
src/ingest/docling_job.py  phase 2: offline Docling entry point for laptop CPU and compute-node CUDA
src/ingest/readers.py      phase 3: DOCX, XLSX, SRT, image names
src/ingest/pieces.py       phase 4: Docling JSON -> text_pieces, tables, warranties
src/ingest/products.py     phase 5: products, aliases, product_changes
src/ingest/latest.py       phase 6: is_latest, superseded_by
src/ingest/checks.py       phase 7: checks 1-7, numbers report
src/common/codes.py        product-code normaliser + match (shared with the gate)
tests/test_ingest_*.py     codes.py spellings, keep rules, file-name parsers, warranty template check
```

Outputs, all under `index/` (gitignored): `sfs.sqlite`, `manifest.csv`, `parsed/<sha256>.json`, `reports/`.

## Contract with the gate (already on `main`)

The gate returns `mapped_paths` (folders relative to the corpus root, e.g. `Product Sheets/02 Fasteners`; `.` = everything) and `resolved_files`. Retrieval uses them to narrow the search, so ingest must make that join exact:

- `documents.file_paths` holds every path **relative to the corpus root, with `/`, exactly as on disk** (`Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf`). Then "is this piece inside a mapped folder?" is a plain prefix test on that path.
- `text_pieces.product_codes` and `warranties.product_code` use the standard spelling from `codes.py`. Retrieval should narrow by these codes, not only by file names: the gate's file-name match misses files whose names write the comma as `_`. Example: `WD-15_dt-en_1025_Fastener_BS-6_1.pdf` doesn't match `BS-6,1`, so a BS-6,1 warranty question gets no warranty file. Reported to the gate owner; ingest's codes cover it either way.
- Pieces from files that ingest skipped (FR Infos attachments, DoP pages 7–21) simply aren't in the database. A folder the gate maps (e.g. `FR Infos`) can still return them as `resolved_files`; retrieval ignores files without pieces.

**`codes.py`:** `feat/core-pipeline` already has a tested normaliser (`src/sfs_assistant/core/codes.py`: `key()`, `split()`, `CodeIndex`). Start from it instead of writing a second one, and add what the ingest plan needs (`exact` / `candidates` / `none`). Agree the final location with the RAG side (item 4 above).

## Phase 0: Setup

```
uv sync --locked --python 3.12
```
- Pin the installed Docling version (it is in `uv.lock`). Check that this version has `OcrMode` and `RapidOcrOptions` (phase 2 needs both); if RapidOCR is an optional extra, add it.
- `.gitignore` covers `resources/`, `index/`, `*.sqlite` and `*.db`.
- `docs/licenses.md`: every tool and model with version, licence and role (Docling MIT, RapidOCR / PP-OCR models Apache-2.0, …).

**Done when:** the dependency sync and local checks run, and the checkpoint directory is ready to stage for phase 2.

## Phase 1: Manifest (laptop, no AI, a few minutes)

Walks all 819 files and decides, for every file and every PDF page, **read or skip, and why**. Nothing is extracted yet.

1. sha256 per file → identical files stored once, all paths kept (P1).
2. Keep rules per folder, see [the folder table](#what-we-keep-from-each-folder).
3. Metadata from folder and file name: type, title, language, version, date, product codes (P10).
4. Per PDF page: character count (pypdf). Under 50 characters → `ocr` (P6).
5. DoPs: pages 2–6 read, 7–21 `other_language`. Operating instructions: lingua-py per page.
6. Warranties: type, edition, family and product from the path; word diff against the template; groups of 9.
7. Text hash per page → identical pages (P4).

**Writes:** `documents`, `pages`, plus `index/manifest.csv` (one row per PDF to parse: sha256, path, page range, count of pages under 50 characters) for phase 2. The count is for the report only; OCR runs on picture regions of every PDF anyway (phase 2).

**Done when:** every file and page has a decision and a reason, and the numbers report shows the kept page count (expected ~1,900).

## Phase 2: Docling on the compute node

**Docling settings (same everywhere, so a laptop rerun gives the same text):**
- OCR **on for every PDF**, `mode = OcrMode.DEFAULT` (= PDF-aware layout regions): regions that have PDF text are read from the PDF; only pictures and scanned areas are cropped and OCR'd. **Never `FULL_PAGE`**: it would replace the PDF's own text, and verbatim quotes would stop matching.
- OCR engine **pinned** to `RapidOcrOptions(backend="onnxruntime", lang=["iso:de"])` (PaddleOCR's PP-OCR models). Don't leave it on auto: auto picks a different engine on a CUDA machine than on a laptop, and RapidOCR's own default language is Chinese.
- Table structure on (Docling's table model), cell matching on.
- For digital tables, use pdfplumber with the ruled product-sheet and text-aligned catalogue templates. Keep both candidates and queue review when their row values differ. Use Docling as fallback when pdfplumber finds no table. Hardboard matrices use manual worksheets.
- Preserve heading paths in extracted pieces. Replace isolated CJK footnote markers only at OCR list-item boundaries, and report other OCR CJK glyphs.
- Page range per file from `manifest.csv` (DoPs: 2–6).
- Save each result with Docling's own JSON export (it keeps pages, boxes, headings and table cells).

1. **Laptop sample.** `uv run --locked python -m src.ingest.docling_job --local` covers 19 pages, including ETA pp. 5–8 and 31–38. Record timing and table disagreements in `index/reports/phase2.md`. **Stop for the visual review** of ETA Table 2 on PDF page 34 and the remaining table decisions.
2. **Stage the compute node.** Sync the locked environment and verify CUDA availability in PyTorch. Use the private project transfer for `index/manifest.csv`, its source PDFs at the same corpus-relative paths, and `index/model-cache/docling/models/`. The checkpoint folder contains `docling-project--docling-layout-heron/`, `docling-project--docling-models/` and `RapidOcr/`. Docling opens these checkpoints directly from disk.
3. **Node sample.** Run `uv run --locked python -m src.ingest.docling_job --local --device cuda` from the node checkout. This uses the same OCR and table settings. Check CUDA sample outputs under `index/parsed/cuda-sample/` and the timing and comparison in `index/reports/phase2-node.md`.
4. **Full run after review.** Process the approved `manifest.csv` on the node, write Docling JSON in `index/parsed/` as each PDF completes, and record per-file errors. Check cached output against the fingerprint and approved page ranges before reusing it.
5. **Transfer results** back to the ingest workspace through the private project transfer. Keep the relative `index/parsed/` paths for phase 4.

**If the ETA OCR numbers are wrong** in step 1: try PaddleOCR-VL on those 33 pages; if that is wrong too, enter those tables by hand (`read_by = docling_ocr` either way, so they're capped at KI Konfidenz Mittel).

**Fallback:** use CPU when CUDA is unavailable.

**Done when:** every kept PDF has a JSON file or a recorded error.

## Phase 3: Other readers (laptop, during phase 2)

- **DOCX memos** (python-docx): paragraphs, tables, headers and footers (dates, P17). Only the DOCX files that phase 1 kept (they differ from their PDF).
- **XLSX** (openpyxl): one piece per row; column names only when the first row is clearly a header (P16).
- **SRT**: per-word entries grouped into 45–90 s passages with start time (P9).
- **FR Images** use the [P15 filename rules](ingest-plan.md#3c-the-other-file-types-p9-p15-p16-p17). Remove the terminal `_high` or `_low` from search text, preserve the exact source path for citations, and keep `Thick insu` and `Thin insu` as application qualifiers outside the product-code list.

**Done when:** every kept non-PDF file has pieces or a recorded error.

## Phase 4: Text pieces and cleaning

From the Docling JSON:
- one piece per paragraph and heading, with `heading`, `page`, `bbox`, `order_no`;
- tables: one piece per row with the column names, plus the whole table; merged cells only where Docling reports the span, else `not stated` (P7);
- repeated lines stored once per document (P8);
- `read_by = docling_ocr` for text from OCR pages;
- warranties: the 9 template texts as `warranty_template` pieces; for each of the 227 files the verbatim page-1 sentence with product and years as a `warranty_line` piece; one `warranties` row per file.

**Done when:** the BS-6,1 table rows read `BS-6,1×300 … PU 500`, and the U+FFFD report is empty or explained.

## Phase 5: codes.py and product tables (during phases 2–4)

- `codes.py` first, with its tests: `bs 6.1`, `BS6,1`, `bs-6,1x300` → `BS-6,1`; `BS-S-6,1` stays separate; `BS-6` → candidates; unknown → none.
- `products` from the product sheets, then DoP and catalogue codes (`has_product_sheet = 0`).
- `product_aliases` from FR Infos (renamings, new codes) and Sika private label.
- `product_changes`: about 20 rows from the change memos, **each checked by hand**.
- `text_pieces.product_codes` filled with `codes.py`.

**Done when:** the `codes.py` tests pass and every product sheet product is in `products`.

## Phase 6: Newest wins

Exact matches only, as in step 6 of the ingest plan: same certificate number with the same product list, same product + document kind + language with a newer version, warranty product + years across editions. Everything else is left current, and doubtful cases go on the hand-check list.

**Done when:** every `superseded_by` has an exact match behind it.

## Phase 7: Checks and handover

Checks 1–7 of the ingest plan (training + extra questions only, never the test set), then `docs/handover-ingest-to-rag.md` with the numbers report, the rebuild command and the rules for the RAG side. The database file is shared privately, never via GitHub.

**Done when:** checks 1–3 pass, 4–6 are reviewed, and the RAG side confirms the database works for them.

## What we keep from each folder

| Folder | Files | We keep | Stored as | Why |
|---|---|---|---|---|
| **Product Sheets** | 57 (213 pages) | everything: overview, fasteners, sleeves, stress plates, tools, Sika private label | pieces; table rows; master list for `products` | The cleanest source per product (lengths, material numbers, substrates). Most practice answers cite them. |
| **Catalogues** | 3 (590 pages) | everything: DE, FR and IT 2025 | pieces; table rows | The current range in the user's language. The three are separate current documents (different languages), not versions of each other. |
| **Hardboard recommendations** | 4 (7 pages) | everything | pieces; table rows | Pre-drilling tables per board. Small, current (01/2026), cited by practice questions. |
| **FR Infos** | 321 | the memo of each folder (84, ~150 pages); DOCX only where it says more than the PDF; 9 XLSX; 13 SRT | pieces; ~20 `product_changes` rows; aliases | The memos announce what changed (discontinued, renamed, replaced). The attachments are old versions (2017 catalogue, ETA-08/0262, ETA v1) or copies: indexing them would put outdated values next to current ones. |
| **DoPs** | 101 (2,121 pages) | pages 2–6: contents + EN, DE, FR, IT (505 pages) | pieces; codes | Pages 7–21 repeat the same declaration in 15 more languages. EN p. 3 holds the facts (product code, intended use, AVCP system 2+, SINTEF, EAD 030351-00-0402, ETA-23/0859, 0769-CPR-VAS-00924, declared performances); DE/FR/IT stay so a citation opens the page in the user's language. Page 2 answers "in which languages?" (FS-010). |
| **ETA** | 2 (39 pages) | ETA-23/0859 v2 2026, all 38 pages; the 1-page KIT certificate | pieces; OCR pieces for pp. 6–38 | The current approval. Pages 2–4 have the pull-out values as text; p. 5 lists which product is on which annex page, so OCR pages get their product codes even if OCR is weak. |
| **isoweld Pull-through Values** | 1 XLSX | every row | sheet rows | Pull-through value per membrane; cited by a practice question. |
| **Operating instructions** | 4 (1,052 pages) | DE/EN/FR/IT pages (lingua-py) | pieces | isoweld-B, IF240, IT260, BSA tool manuals; most pages are the same manual in other languages. |
| **FR Images** | 67 JPG | file name only; 9 copies in `New folder` dropped by fingerprint | `image` pieces | The name holds type, substrate and products (`AI_Steel_RP48_RP75_BS-4,8_high.jpg`), so the UI can show the matching picture. No vision model needed. |
| **Warranties** | 227 (454 pages) | 9 template texts (3 types × 2 editions + welding); one row per file; one verbatim line per file | `warranty_templates`, `warranties`, pieces | Within one type and edition, files differ only in the product name. 9 texts instead of 227; "which warranty for BS-6,1?" becomes a lookup. |
| **FM CoC documents** | 25 (1 page each) | everything | pieces; `is_latest` per certificate | Short FM approval certificates. 7 numbers have an older and a 2022 version; the newer one wins only when it lists the same products. |
| **EPDs** | 3 (42 pages) | everything | pieces; table rows | Environmental data for isofast, isotak, isoweld (03/2024). Small; the only source for those questions. |
| **International contact sheet** | 1 (2 pages) | everything | pieces | Used for the "where to ask" part of a "not documented" answer. |
| **Partial safety factors Ym** | 1 (18 pages) | everything | pieces; table rows | Safety factor per country used in the Roof Calculator. Small. The answer rules still block wind-load design values. |
| **Roof Calculator FM calculations** | 1 (28 pages) | everything | pieces | Training slides on FM calculations. Small; design questions are still pointed to the Roof Calculator. |

**Pages read** *(estimate; phase 1 gives the real number)*: catalogues 590 + DoPs 505 + operating instructions ~250 + product sheets 213 + FR Info memos ~150 + EPDs 42 + ETA 39 + Roof Calculator 28 + FM CoC 25 + warranty templates 18 + Ym 18 + hardboard 7 + contact sheet 2 ≈ **1,900 of 8,300**.
