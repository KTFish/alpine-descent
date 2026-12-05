# Ingest plan v2 (step 1, owner: Ahlem)

## Goal
Look at all **819 SFS files**, read the ones our keep rules select (about 1,900 of the 8,300 PDF pages) correctly, and store them in **one database file**, `index/sfs.sqlite`. Every file that isn't read has a recorded reason. The RAG team searches this file to answer questions. Every piece of text keeps its **document and page**, so every answer can be cited. **No value is ever guessed.**

## The decisions

| # | Topic | Decision |
|---|---|---|
| 1 | Tool for PDFs | **Docling** runs a laptop sample, then the full manifest on the private 96 GB VRAM compute node after visual table review. Both use the prepared local checkpoints and the same parsing options. The database is shared privately. |
| 2 | Warranties | **3 warranty types** (10, 15, 20 years). Within one type and edition, every file has the same text; only the product name changes. So we store **the template text once per type** (9 templates: 3 types × 2 editions + the isoweld welding warranty) and **one table row per file**: product, family, type. Every file is still compared with its template; a file that differs in more than the product name is read fully and reported. |
| 3 | Pages that appear in two files | Read **once**, if the text is identical (text hash). All places are remembered. Mostly not needed any more: the 2017 catalogue, the main source of copies, is an FR Infos attachment and isn't ingested (decision 8). |
| 4 | Other languages | **DoPs:** fixed pages 2–6 (contents page + EN, DE, FR, IT); all 101 DoPs have the same 21-page layout. **Operating instructions:** **lingua-py** tags each page; skip only pages it's **sure** are not DE/EN/FR/IT; unclear pages are always read. |
| 5 | Order | All kept documents are read the same way, with full quality, in any order. |
| 6 | Storage | 9 tables (see "The database"). Lines that repeat on many pages are kept **once** per document. |
| 7 | Checks | 7 checks; checks 1 to 3 must pass before any delivery. The test set is never used. |
| 8 | FR Infos | Keep **the memo** of each folder (+ the DOCX when it says more than the PDF), the **Excel files** and the **transcripts**. The other attachments (old catalogue, old ETAs, certificates, tool manuals, images, presentations, stock list) are **not ingested**: they are copies or older versions of documents we have elsewhere, and old versions would compete with the current ones in search. |

## The patterns we found in the data

These are the reasons the plan looks the way it does. Each step below says which of them it handles.

| # | Pattern | Measured in our data |
|---|---|---|
| P1 | **Identical files** in several folders | 61 groups, 84 extra copies; 58 are images copied into `FR Infos/2022/2022_001 FR Images` |
| P2 | **Same memo as DOCX and PDF** | 5 pairs; 2 almost identical, 3 differ (e.g. only the DOCX of 2021_002 says "Plant 7164, CZ-Jirny") |
| P3 | **Warranties from templates** | 227 files, 2 pages each. 3 types (10/15/20 years) in 2 editions: 10/2025 (72 products) and 04/2022 (19 older products, none of them also in 10/2025) + 3 isoweld welding files (12/2025). Fastener, sleeve and stress plate files of one type and edition differ **only in the product name** (checked with a word diff) |
| P4 | **Identical pages inside different files** | 407 pages; mainly the 2017 catalogue (FR Infos 2017_001), stored as a whole book and as 14 chapters |
| P5 | **The same text in about 20 languages** | each DoP: 21 pages, one declaration in ~20 languages; isoweld-B manual: 562 pages |
| P6 | **Scanned pages without real text** | 214 pages with no text + 149 with under 50 characters (incl. 33 ETA pages that only carry a stamped header) |
| P7 | **Merged table cells** | BS-6,1 product sheet p. 2: pack unit "1000" covers 35–70 mm, "500" covers 80–300 mm. (The `×` in `BS-6,1×300` is stored correctly as U+00D7; it only *prints* as `�` in the Windows console. Check with `ascii(text)`.) |
| P8 | **Lines repeated on many pages** | 182 PDFs; some are noise (disclaimer), some are facts (DoP certificate number, testing institute, date) |
| P9 | **Transcripts stored twice or empty** | 5 TXT files copy their SRT; 9 identical "no spoken narration" files; the SRT has one entry per word |
| P10 | **Information in file names** | date, version, language, product, certificate number |
| P11 | **One product, many spellings** | `BS-6,1`, `BS-6.1`, `BS-6_1`, `bs 6,1`, `BS-6,1×300`; but `BS-S-6,1` is a different product |
| P12 | **Old and new versions of the same document** | FM certificate 3019615 from 2005 and 2022; ETA 23-0859 v1 (2024) and v2 (2026); warranties 04/2022 and 10/2025 |
| P13 | **FR Infos = one memo + attachments** | 84 memos (~150 pages) vs 242 attachments (~3,550 PDF pages, ~600 MB); about 20 memo titles announce a change: discontinued, renamed, replaced, new generation |
| P14 | **Stock data** | `Plates.TXT`, an SAP stock list inside FR Infos 2019_002 (not ingested; the gate answers stock questions with "No answer") |
| P15 | **Images described only by their name** | `AI_Concrete_FI-P-6,8_DT-6,3_high.jpg` = substrate + products; in FR Infos, names like `IMG_0247.jpg` say nothing |
| P16 | **Excel sheets with and without header rows** | the first row is sometimes a header, sometimes data |
| P17 | **Dates hidden in DOCX footers** | FR Info issue dates are often only in the footer |

---

## Step 1: Prepare

**What it does:** sets up the working environment and the rules, before any document is read.
- Adds every tool with `uv add` (versions pinned in `uv.lock`, like the rest of the repo), so teammates and SFS can rebuild exactly the same setup.
- Creates `docs/licenses.md`: every tool and model with version, license and role. The technical report has to list every model, and SFS needs free licenses. PyMuPDF must not be in the final version.
- Checks that the dataset is at `resources/raw/SFS_HackApertus_Basel_2026/` (where the gate reads it, via `resources.py`), and that git ignores `resources/`, `index/` and database files.
- Prepares the local Docling checkpoints and stages the approved PDF paths on the private compute node for phase 2.
- Reuses the readers that already worked in the first attempt (branch `ingest-v1`): DOCX, XLSX and SRT. PPTX and the stock list aren't needed any more (they are FR Infos attachments, decision 8).

**Done when:** a teammate can install everything with one command, and the license list is complete.

---

## Step 2: First pass over all files (fast, no GPU)

**What it does:** looks at every file and every page **quickly** (simple text reading, no AI model) and decides for each page: **read it, or skip it, and why.** Nothing is extracted for the database yet; this step only decides.

### 2a. Identical files (P1)
- Computes a **fingerprint** (SHA-256) of each file. Two files with the same fingerprint are identical byte for byte, so this is certain.
- Each identical file is stored **once**, with **all its places** in `documents.file_paths`. The folder can carry meaning (an image that belongs to an FR Info), so no place is lost.

### 2b. Same memo as DOCX and PDF (P2)
- For the 5 pairs with the same name, both texts are compared.
- Almost identical (2021_003, 2021_005) → the DOCX is skipped, because the PDF has page numbers for citations. `status = skipped`, `note = same text as PDF <doc_id>`.
- Different (2021_001, 2021_002, 2021_004) → **both are kept**, because the DOCX has extra content.

### 2c. Pages without real text (P6)
- Counts the characters on every PDF page.
- **Under 50 characters → the page is marked as an image page** and listed in the numbers report. The limit is 50 and not 0, because the 33 scanned ETA pages carry a stamped line like `ETA 23-0859-v2-2026-04-14 - page 6 of 38`. With "0 characters" they'd be missed, and that ETA is the current approval. (OCR itself runs on every PDF in step 3b, but only on picture regions.)

### 2d. Identical pages in different files (P4)
- Hashes the normalised text of every page (more than 200 characters, so near-empty pages don't match). One pass, no page-by-page comparison.
- Same hash → the page is read **once**. The copy is recorded in `pages` with `reason = same_page`, `same_as_doc_id` and `same_as_page`.
- Expected to find little: the 2017 catalogue, the main source of copies, isn't ingested (2h).

### 2e. Languages (P5)
- **DoPs: fixed rule.** All 101 DoPs have the same 21 pages: p. 1 cover, p. 2 contents (list of languages), p. 3 EN, p. 4 DE, p. 5 FR, p. 6 IT, pp. 7–21 other languages. Pages 2–6 are read; 7–21 are skipped with `reason = other_language`. The values are the same in every language, so nothing is lost. Page 2 is kept because practice question FS-010 asks which languages exist.
- **Operating instructions** (isoweld-B: 562 pages, and the IF240 / IT260 manuals): **lingua-py** gives each page a language and a confidence score (`pages.language`, `pages.language_confidence`).
  - **Sure** and DE/EN/FR/IT → read.
  - **Sure** and another language → skipped, `reason = other_language`.
  - **Not sure** (drawings, number tables, mixed languages) → **always read**.
- **The small test runs first** on the isoweld-B manual: we look by eye at what would be skipped, and only then apply it.

### 2f. Warranties (P3)
- Reads type, edition, family and product from the **folder and file name**: `Warranties/15 Years/Sleeves/WD-15_dt-en_1025_Sleeve_ASTL50.pdf` → 15 years, edition 10/2025, sleeve, `ASTL50`. Old edition: `WD-15_RP48_dt-en_04-2022.pdf`. Welding: `WD-15_Welding_dt-en_1225.pdf`.
- Groups the files into **9 templates**: years (10/15/20) × edition (10/2025, 04/2022), plus the 3 welding files.
- Compares **every** file word by word with its template, after replacing the product name. Only the name differs → the file goes into the warranty list (step 8) and isn't read by Docling. **Anything else** differs → the file is read fully and reported.

### 2h. FR Infos (P13, decision 8)
- In each FR Infos folder, the **memo** is the PDF directly in the folder whose name contains `FR Info` / `FR_Info` / `FR-Info`, or, for 2019_005–2020_001, the PDF named like the folder.
- Kept: the memo; the memo DOCX only where it differs from the PDF (2b); all `.xlsx`; the `.srt` transcripts (not their TXT copies).
- Not ingested, `reason = fr_info_attachment`: all other PDFs, JPGs, PPTX, the other DOCX files and `Plates.TXT`.
- 2 folders are empty (2017_002, 2018_004); they are listed in the numbers report.

### 2g. Repeated lines (P8)
- Finds lines that appear on **at least 3 pages and at least 60%** of the pages of the same document (e.g. "All information is non-binding…", "0769-CPR-VAS-00924").
- They're marked here and handled in step 4.

**Writes to:** `pages` (one row per PDF page: `decision`, `reason`, `language`, `char_count`…) and the first fields of `documents` (`doc_id`, `file_paths`, `sha256`, `status`, `note`).

**Done when:** every page has a decision, and every skip has a reason.

---

## Step 3: Read the content

**What it does:** extracts the real content from every file and page that step 2 marked "read".

### 3a. PDFs with Docling and pdfplumber (prepares P7)
- Docling provides text, heading levels, reading order, and OCR. Extract ruled product-sheet tables with pdfplumber's line strategies and explicit outer column edges. Use text-aligned columns and horizontal rules for catalogue selection tables, and split CL from the sleeve code.
- Keep Docling tables as fallback on pages where pdfplumber finds no table. Put pages with conflicting row values on the phase 2 review list. Fill hardboard pre-drilling matrices from the manual worksheets.
- The laptop sample is reviewed by eye. The full run then uses the private CUDA compute node, reading source PDFs from the same corpus-relative paths and writing Docling JSON under `index/parsed/`. Both runs load local checkpoints with the same parsing options.
- Only the pages marked "read" in step 2 are sent (Docling `page_range`), so DoPs cost 5 pages, not 21.
- Each document's result is **saved** (cache, `index/parsed/<sha256>.json`). A re-run only reads files that changed.

### 3b. Pictures and scanned pages with OCR (P6)
- Docling's OCR is **on for every PDF** in its default mode: it finds the regions of each page, reads regions that have PDF text **from the PDF**, and crops only pictures and scanned areas for OCR. So normal text stays verbatim, and text inside pictures (e.g. the table image in FR Info 2024-003, the 33 ETA annex pages) is read too. Never full-page OCR: it would replace the PDF's own text.
- OCR engine pinned: RapidOCR (PaddleOCR's PP-OCR models), language set to German, the same on the HF Job and on a laptop.
- Pieces from OCR'd regions get `read_by = docling_ocr`, because OCR can misread numbers (`6,1` → `6.l`). Later steps know not to trust a number that only appears there.

### 3c. The other file types (P9, P15, P16, P17)
- **DOCX** (python-docx): paragraphs, tables, **and headers and footers**, because the FR Info dates are often only in the footer (P17).
- **XLSX** (openpyxl): one piece per row. Column names are used only when the first row is **clearly** a header (P16).
- **SRT transcripts:** the per-word entries are grouped into passages of about 45–90 seconds, each with its start time. The 5 TXT copies and the 9 "no spoken narration" files are skipped (P9).
- **Images** (`FR Images` only): describe the image type, substrate, application qualifiers, and product codes. For `AI_Concrete_FI-P-6,8_DT-6,3_low.jpg`, the search text is `Application image. Substrate: Concrete. Products: FI-P-6,8, DT-6,3.` Strip only the final `_high` or `_low` from the name used for search. Preserve the original corpus-relative filename in `documents.file_paths` so the gate and citations can resolve it exactly. Keep `Thick insu` and `Thin insu` as application qualifiers and put only product identifiers in `product_codes`. Accept the documented space variant between the substrate and first code. Use SHA-256 for deduplication, so two resolution variants can share a search description and still retain their own source paths.

**Writes to:** `text_pieces` (rough form; cleaned in step 4).

**Done when:** every file is read or has a recorded reason why not, and failed files are listed in `documents.note`.

---

## Step 4: Clean the text pieces

**What it does:** turns the raw content into clean pieces the RAG team can use directly.

### 4a. Tables (P7)
- **One piece per row, with the column names**, e.g. `Product code: BS-6,1×300 | L mm: 300 | PU: 500 | Material no.: 2156413`. A row then makes sense on its own.
- **Plus the whole table as one piece,** for "list all" questions like "Which lengths does BS-6,1 come in?".

### 4b. Merged cells (P7)
- A value is filled into other rows **only** where the cell really spans them (Docling reports this).
- Every other empty cell → `not stated`. **Never filled by guessing.**
- Example: pack unit "500" spans 80–300 mm, so the 300 mm row gets 500. The TL (thread length) column must be checked against the page, not assumed.

### 4c. Special characters (P7)
- All text is read and written as UTF-8. `×` (U+00D7) stays `×`; nothing is replaced.
- Check: a real replacement character (U+FFFD) in a stored piece is **reported**, never fixed by guessing which character it was.
- Replace an isolated CJK glyph with `*` only if OCR produced it at the beginning or end of a list item. Record other CJK glyphs found in OCR text for review.

### 4d. Repeated lines (P8)
- Each line found in 2g is stored **once** as `kind = repeated_text`.
- `page` = the first page where it appears; `location` = how often, e.g. `on 19 of 21 pages`.
- The copies on the other pages are dropped. The facts (certificate number, testing institute, date) stay, and search isn't flooded.

### 4e. Location of every piece
- PDFs: `page` + `bbox` (position on the page, `[left, top, right, bottom]` in PDF points, measured from the top left).
- Other files: `location` (`sheet=…;row=…`, `slide=3`, `00:01:05`).
- **No piece without a source.**
- Carry the full section heading path into each text piece and retrieval chunk, for example `Old definition (SFS) > Seam fastening`.

**Writes to:** `text_pieces` (final form: `kind`, `heading`, `text`, `page`, `location`, `bbox`, `order_no`, `read_by`).

**Done when:** tables are rows with column names, and the U+FFFD report is empty or every entry is explained.

---

## Step 5: Document information (P10, P17)

**What it does:** fills in, for every document, what kind it is, what it's called, its language, its date and its version.

**Where the information comes from, in this order:**
1. **The folder and the file name** (P10). Examples:
   - `BS-6.1_Product Sheet_EN_V3.01.pdf` → product sheet, BS-6,1, English, version 3.01
   - `FR Info_2015_001_FR Info_2015_08_06.pdf` → FR Info, 6 Aug 2015
   - `2026_01_06 Hardboard pre-drilling recommendations_Knauf_Aquapanel_en.pdf` → hardboard, 6 Jan 2026, English
   - `ETA 23-0859-v2-2026-04-14.pdf` → ETA 23-0859, version 2, 14 Apr 2026
   - `FM CoC_3019615_20220606_….pdf` → FM certificate 3019615, 6 Jun 2022
2. **The document itself:** the first page, the DOCX footer (P17), or the repeated date line of a DoP ("Heerbrugg, 14.04.2026").
3. **Nothing found** → empty, `date_source = none`. **Never invented.**

`date_source` records where the date came from (`filename`, `first_page`, `pdf_properties`, `none`), so the RAG team knows how reliable it is.

**Writes to:** `documents.doc_type`, `title`, `language`, `doc_date`, `date_source`, `version`.

**Done when:** every document has a kind and a title, and every date has its source.

---

## Step 6: Newest wins (P12)

**What it does:** marks which documents were replaced by a newer version. **Old versions are kept**, only marked, so nothing is lost.

**A document is marked as replaced only on an exact match:**
- same certificate number **and** the newer file lists every product of the older one: FM CoC 3050259 BS-6,1 from **2016** → replaced by the one from **2022**. 7 certificate numbers have an older and a 2022 version. Careful: `PR471770` has two 2025 files for **different** products (RP48n/RP50n and RP75n), so both stay current. When the product lists differ (3019615: 2005 lists TPP, 2022 lists RP48 instead), the older file is **not** marked; it goes on the hand-check list.
- same exact product code + same kind of document + same language, with a newer version
- same warranty product (after `codes.py`) + same years, edition 04/2022 → replaced by 10/2025. Today no product is in both editions (`RP48` and `RP48n` are different products), so this rule is expected to mark nothing.

Old ETAs (ETA-08/0262 from 2017 and 2021, ETA 23-0859 v1) and the 2017 catalogue need no mark: they are FR Infos attachments and aren't ingested (decision 8).

**Never on:**
- similar names: `BS-6,1` ≠ `BS-S-6,1`, `R45` ≠ `RP45`
- different languages: the DE, FR and IT catalogues are three current documents

**When in doubt, no mark.** For conflicts between **different** documents (e.g. an FR Info changing one value of a catalogue), the RAG team puts the newer date first.

**Writes to:** `documents.is_latest` (1/0), `documents.superseded_by`, `warranties.is_latest`.

**Done when:** every replaced document points to its newer version, and every mark has an exact match behind it.

---

## Step 7: Product codes (P11)

**What it does:** makes sure a product is found however the user writes it, without ever mixing up two products.

### 7a. `codes.py` (shared with the RAG team)
- Unifies **spelling only:** uppercase, `.` or `_` → `,`, spaces and hyphen, `x` → `×`, length split off. So `bs 6.1`, `BS6,1` and `bs-6,1x300` all become `BS-6,1` (length 300).
- **Never** drops or changes a letter or number.
- `match_code(text)` answers:
  - `exact` → the product is clear, answer
  - `candidates` → several products fit (`BS-6` → BS-6,1, BS-6,7, BS-6,8), **the bot asks back**
  - `none` → nothing fits. **Never** replaced by a similar-looking product, and **not** a reason to stop: the code may be a typo or appear only in a catalogue, so the RAG side searches anyway and says "not documented" only if search also finds nothing
- Used in this step **and** later by the RAG team for questions, so both sides spell codes the same way.

### 7b. Product list
- Master list from the **product sheets** (clean, one product each).
- Plus codes from the DoPs and the catalogue, with `has_product_sheet = 0`.

### 7c. Old and other names
- From FR Infos, e.g. `isotak260` → `IT260` (2016_006), old sleeve codes R48/RP48 (2017_011).
- Sika private-label names listed in FR Info 2015_003 (`Sarnafast SF-4,8`, `SBF-6,0`, `KT-82x40` …) and the `06 Sika Private Label` product sheets. Only where a document states which SFS product it is; never guessed.

### 7d. Codes in every text piece
- Each text piece gets the codes it mentions, in standard spelling.

**Writes to:** `products`, `product_aliases`, `text_pieces.product_codes`, plus the file `src/common/codes.py`.

**Done when:** every product sheet product is in the list, and `codes.py` passes tests with the spellings above, including `BS-S-6,1` staying separate.

---

## Step 8: Warranty list (P3)

**What it does:** turns the 227 warranty files into 9 template texts and one small table, instead of 227 near-identical texts.
- **`warranty_templates`:** one row per template (type 10/15/20 years × edition, plus welding). Its full text is read once by Docling (step 3) from one example file and stored as normal `text_pieces` with `kind = warranty_template`, so search finds the conditions ("What does the 15-year warranty exclude?").
- **`warranties`:** one row per warranty file: product, family (fastener / sleeve / stress plate / welding), type (years), edition, template.
- **One small piece per file** (`kind = warranty_line`): the sentence on page 1 that names the product and the years, copied **verbatim** from that file. Search finds "BS-6,1 15 years", and the quote check still works, because the quote really is in that file.
- The citation points to the **product's own file**, not the example.
- Answers like "Is there a 20-year warranty for BS-6,1?" become an exact lookup: BS-6,1 has 10 and 15 years.

**Writes to:** `warranty_templates`, `warranties`, `text_pieces`.

**Done when:** all 227 files are either in the list or were read fully because they differed (and are reported).

---

## Step 9: Product changes (P13)

**What it does:** records which products were discontinued, renamed or replaced, so the bot never recommends a discontinued product just because an old catalogue page still lists it.
- Source: the roughly 20 FR Infos whose titles announce a change, e.g.:
  - `2017_012_Product pruning DT-S-6,3` → discontinued
  - `2016_006_Renaming isotak260 into IT260` → renamed
  - `2018_011_Replacement IW-T-5,0 with IWF-5,2` → replaced
  - `2017_003_New generation IR2-4,8 and BS-4,8` → new generation (same name, possibly new values)
- Titles that don't name the product (`isotak pruning`) → the codes come from the memo text.
- **Each entry is checked by hand** (`checked_by_hand = 1`), since there are only about 20.

**Writes to:** `product_changes`.

**Done when:** all change FR Infos are recorded and checked.

---

## Step 10: Checks

**What it does:** proves the reading is correct before anything is delivered.

| # | Check | How | Required |
|---|---|---|---|
| 1 | **Practice questions** | for each training and extra question, the numbers, codes and names of the expected answer must be in our text **on the cited page**. Questions with nothing to check are reported as "not checkable", not "passed". | **yes** |
| 2 | **Trap test** (P7) | BS-6,1×300 → pack unit 500, never 1000; 35–70 mm → 1000. "Must not say" never appears as a fact in our text | **yes** |
| 3 | **Tables by eye** | about 8 tables next to a picture of the real page: BS-6,1 p. 2, Knauf Aquapanel p. 2, System Overview p. 1, catalogue 2025 p. 192, FI-R-20 p. 3, one DoP, one hardboard table | **yes** |
| 4 | **Missing text** | pages where Docling gives clearly less text than the fast reader | reviewed by Ahlem |
| 5 | **Skips** | a few skipped pages of each kind (language, identical page) looked at | reviewed by Ahlem |
| 6 | **Warranties** | the files that didn't match their base text | reviewed by Ahlem |
| 7 | **Numbers report** | files read and failed, pages skipped by reason, OCR pages, pieces per kind | goes into the handover |

**Rules:** a check only counts if it was **actually run**. The **test set is never used.** If check 1, 2 or 3 fails, it's fixed before delivery.

**Done when:** checks 1 to 3 pass, and 4 to 6 have been reviewed.

---

## Step 11: Handover to the RAG team

**What it does:** gives the RAG team what they need.
- **Code** → pushed to GitHub (never the data).
- **Database file** → shared privately (USB or private message), or the RAG team rebuilds it with one command.
- **`docs/handover-ingest-to-rag.md`** updated with:
  - what's included, the numbers from check 7, known problems
  - the command to rebuild the database
  - the rules for them:
    - search filters on `is_latest = 1`
    - when sources disagree, the newer one first; dated beats undated; both undated → "not certain"
    - use `codes.py` for questions
    - a number only found in `docling_ocr` text → confidence "Mittel" at most
    - search **prefers** the user's language but **never excludes** others (all product sheets are English only)
    - `codes.py` "none" → search anyway; "not documented" only if search also finds nothing
    - build search chunks from `text_pieces` in the index build (Stage 2b): join consecutive paragraph pieces with the same heading on the same page up to ~1000–1500 characters; table rows, whole tables, warranty lines and transcript passages stay as they are; every chunk gets the header `[title | language | version | p. N]`

**Done when:** the RAG team has the database and the handover, and has confirmed it works for them.

---

## The database: `index/sfs.sqlite`

### `documents`: one row per file
| Column | Type | Meaning | Example |
|---|---|---|---|
| `doc_id` | TEXT | ID: first 16 characters of the file fingerprint | `a3f9c2e81b4d7f06` |
| `file_paths` | TEXT (list) | every place this exact file exists | `["Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf"]` |
| `sha256` | TEXT | full file fingerprint | `a3f9c2e8…` |
| `doc_type` | TEXT | kind of document | `product_sheet`, `dop`, `fr_info`, `catalogue`, `warranty`, `fm_certificate`, `eta`, `epd`, `hardboard`, `operating_instructions`, `image`, `transcript`, `other` |
| `title` | TEXT | name used in citations | `Product Sheet BS-6,1` |
| `language` | TEXT | language(s) of the document | `EN`, `DE,EN`, `unclear` |
| `doc_date` | TEXT or empty | date, never invented | `2026-01-06` |
| `date_source` | TEXT | where the date came from | `filename`, `first_page`, `pdf_properties`, `none` |
| `version` | TEXT or empty | version number | `3.01` |
| `page_count` | INTEGER | number of pages | `5` |
| `is_latest` | INTEGER | 1 = newest version, 0 = replaced | `1` |
| `superseded_by` | TEXT or empty | `doc_id` of the newer version | `7b21…` |
| `status` | TEXT | `read` or `skipped` | `read` |
| `note` | TEXT or empty | reason for a skip or an error | `skipped: same text as PDF 9c4e…` |

### `text_pieces`: every paragraph, table row and so on
| Column | Type | Meaning | Example |
|---|---|---|---|
| `piece_id` | TEXT | ID | `a3f9c2e81b4d7f06_p2_r17` |
| `doc_id` | TEXT | which document | `a3f9c2e81b4d7f06` |
| `page` | INTEGER or empty | page number, used in the citation | `2` |
| `location` | TEXT or empty | place in files without pages, or how often a repeated line appears | `sheet=Tabelle1;row=12`, `slide=3`, `00:01:05`, `on 19 of 21 pages` |
| `bbox` | TEXT or empty | position on the page `[left, top, right, bottom]` in PDF points, from the top left | `[56.7, 410.2, 540.1, 422.8]` |
| `order_no` | INTEGER | reading order inside the document | `143` |
| `kind` | TEXT | type of piece | `paragraph`, `table_row`, `table`, `repeated_text`, `transcript`, `sheet_row`, `image`, `warranty_template`, `warranty_line` |
| `heading` | TEXT or empty | section the piece belongs to | `Product Range` |
| `text` | TEXT | the content; table rows carry the column names | `Product code: BS-6,1×300 \| L mm: 300 \| PU: 500 \| Material no.: 2156413` |
| `language` | TEXT | from lingua-py | `EN`, `unclear` |
| `product_codes` | TEXT (list) | product codes in this piece, standard spelling | `["BS-6,1"]` |
| `read_by` | TEXT | which tool produced it | `docling`, `docling_ocr`, `python-docx`, `openpyxl`, `srt_reader`, `filename` |

### `pages`: what happened to every PDF page
| Column | Type | Meaning | Example |
|---|---|---|---|
| `doc_id` | TEXT | document | `5d0e…` |
| `page` | INTEGER | page number | `7` |
| `decision` | TEXT | `read` or `skipped` | `skipped` |
| `reason` | TEXT or empty | why skipped | `same_page`, `other_language` |
| `same_as_doc_id` | TEXT or empty | where the identical page is | `e812…` |
| `same_as_page` | INTEGER or empty | its page number | `45` |
| `language` | TEXT | from lingua-py | `CS` |
| `language_confidence` | REAL | how sure lingua-py is, 0 to 1 | `0.97` |
| `char_count` | INTEGER | amount of text on the page; under 50 → OCR | `1830` |

### `products`: the product list
| Column | Type | Meaning | Example |
|---|---|---|---|
| `product_code` | TEXT | standard spelling | `BS-6,1` |
| `category` | TEXT | kind of product | `fastener`, `sleeve`, `stress_plate`, `tool`, `other` |
| `has_product_sheet` | INTEGER | 1 if a product sheet exists | `1` |
| `source_doc_id` | TEXT | where the product is defined | `a3f9…` |

### `product_aliases`: old or other names of the same product
| Column | Type | Meaning | Example |
|---|---|---|---|
| `alias` | TEXT | old or other name | `isotak260` |
| `product_code` | TEXT | current standard code | `IT260` |
| `source_doc_id` | TEXT | document that says so | FR Info 2016_006 |

Different spellings of the same code (`BS-6.1`, `bs 6,1`) are **not** stored here; `codes.py` handles them.

### `product_changes`: discontinued, renamed, replaced
| Column | Type | Meaning | Example |
|---|---|---|---|
| `product_code` | TEXT | product | `IW-T-5,0` |
| `change` | TEXT | kind of change | `discontinued`, `renamed`, `replaced`, `new_generation` |
| `detail` | TEXT | what exactly | `replaced by IWF-5,2` |
| `change_date` | TEXT | date of the announcement | `2018` |
| `source_doc_id` | TEXT | the FR Info | FR Info 2018_011 |
| `checked_by_hand` | INTEGER | 1 once a person has confirmed it | `1` |

### `warranty_templates`: the 9 template texts
| Column | Type | Meaning | Example |
|---|---|---|---|
| `template_id` | TEXT | ID: type + edition (+ welding) | `WD-15_2025-10`, `WD-15_welding_2025-12` |
| `years` | INTEGER | warranty type: 10, 15 or 20 | `15` |
| `edition_date` | TEXT | edition | `2025-10` |
| `scope` | TEXT | `product` (fasteners, sleeves, stress plates share one text) or `welding` | `product` |
| `example_doc_id` | TEXT | the file Docling read fully; its text is in `text_pieces` (`kind = warranty_template`) | `c41a…` |

### `warranties`: one row per warranty file
| Column | Type | Meaning | Example |
|---|---|---|---|
| `doc_id` | TEXT | the product's **own** file, used in the citation | `88f2…` |
| `product_code` | TEXT | product, standard spelling | `BS-6,1` |
| `family` | TEXT | product family | `fastener`, `sleeve`, `stress_plate`, `welding` |
| `years` | INTEGER | warranty type: 10, 15 or 20 | `15` |
| `edition_date` | TEXT | edition | `2025-10` |
| `template_id` | TEXT | which template text | `WD-15_2025-10` |
| `is_latest` | INTEGER | 0 if a newer edition exists for the same product and years | `1` |

---

## Rules that always apply
- Never guess a value, never invent a date.
- Never commit documents, extracted text, the database or embeddings (SFS terms of use).
- Never use the test set (`practice_set/SFS_test_set_5`).
- Every skipped page or file has a recorded reason.
- Delete all data copies after the event unless SFS agrees otherwise in writing.

## Still open
1. **Compute-node throughput:** time the CUDA sample on the 96 GB VRAM node and use the approved manifest page count to estimate the full run duration.
2. Should the 04/2022 warranty products (19, e.g. `RP48`, `TI-6.3`) be marked as old? They aren't in the 10/2025 edition under the same code. Ask SFS; until then they stay `is_latest = 1`.

How the steps are built and run, phase by phase, and what we keep from each folder: [ingest-implementation.md](ingest-implementation.md).
