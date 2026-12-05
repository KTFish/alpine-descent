# Ingest plan v2 (step 1, owner: Ahlem)

## Goal
Read all **819 SFS files** correctly and store them in **one database file**, `index/sfs.sqlite`. The RAG team searches this file to answer questions. Every piece of text keeps its **document and page**, so every answer can be cited. **No value is ever guessed.**

## The 7 decisions

| # | Topic | Decision |
|---|---|---|
| 1 | Tool for PDFs | **Docling**, on the teammate's computer with the 16 GB GPU. Only free licenses SFS can use later (no PyMuPDF in the final version). The database is shared privately, never via GitHub. |
| 2 | Warranties | Docling reads **one example per base text** (about 9). **Every** file is checked line by line against its base text. If only the product name differs, the file goes into the warranty list; if anything else differs, the file is read fully. |
| 3 | Pages that appear in two files | Read **once**, if the text is identical **and** the pictures of both pages match. All places are remembered. For the 2017 catalogue, the whole book is the main copy. |
| 4 | Other languages | **lingua-py** tags each page. Skip only pages it's **sure** are not DE/EN/FR/IT; unclear pages are always read. **Small test first** (3 DoPs + isoweld-B manual). |
| 5 | Order | All documents are read the same way, with full quality, in any order. |
| 6 | Storage | 8 tables (see "The database"). Lines that repeat on many pages are kept **once** per document. |
| 7 | Checks | 7 checks; checks 1 to 3 must pass before any delivery. The test set is never used. |

## The patterns we found in the data

These are the reasons the plan looks the way it does. Each step below says which of them it handles.

| # | Pattern | Measured in our data |
|---|---|---|
| P1 | **Identical files** in several folders | 61 groups, 84 extra copies; 58 are images copied into `FR Infos/2022/2022_001 FR Images` |
| P2 | **Same memo as DOCX and PDF** | 5 pairs; 2 almost identical, 3 differ (e.g. only the DOCX of 2021_002 says "Plant 7164, CZ-Jirny") |
| P3 | **Warranties from base texts** | 227 files from about 9 base texts; only the product name and footer change |
| P4 | **Identical pages inside different files** | 407 pages; mainly the 2017 catalogue, stored as a whole book and as 14 chapters |
| P5 | **The same text in about 20 languages** | each DoP: 21 pages, one declaration in ~20 languages; isoweld-B manual: 562 pages |
| P6 | **Scanned pages without real text** | 214 pages with no text + 149 with under 50 characters (incl. 33 ETA pages that only carry a stamped header) |
| P7 | **Merged table cells and a broken × sign** | BS-6,1 product sheet p. 2: pack unit "1000" covers 35–70 mm, "500" covers 80–300 mm; `×` comes out as `�` |
| P8 | **Lines repeated on many pages** | 182 PDFs; some are noise (disclaimer), some are facts (DoP certificate number, testing institute, date) |
| P9 | **Transcripts stored twice or empty** | 5 TXT files copy their SRT; 9 identical "no spoken narration" files; the SRT has one entry per word |
| P10 | **Information in file names** | date, version, language, product, certificate number |
| P11 | **One product, many spellings** | `BS-6,1`, `BS-6.1`, `BS-6_1`, `bs 6,1`, `BS-6,1×300`; but `BS-S-6,1` is a different product |
| P12 | **Old and new versions of the same document** | FM certificate 3019615 from 2005 and 2022; ETA 23-0859 v1 (2024) and v2 (2026); warranties 04/2022 and 10/2025 |
| P13 | **FR Infos announcing product changes** | about 20 titles: discontinued, renamed, replaced, new generation |
| P14 | **Stock data** | `Plates.TXT`, an SAP stock list (stock questions should get "No answer") |
| P15 | **Images described only by their name** | `AI_Concrete_FI-P-6,8_DT-6,3_high.jpg` = substrate + products; in FR Infos, names like `IMG_0247.jpg` say nothing |
| P16 | **Excel sheets with and without header rows** | the first row is sometimes a header, sometimes data |
| P17 | **Dates hidden in DOCX footers** | FR Info issue dates are often only in the footer |

---

## Step 1: Prepare

**What it does:** sets up the working environment and the rules, before any document is read.
- Creates `.venv` with every tool and lists them with versions in `requirements.txt`, so teammates and SFS can rebuild exactly the same setup.
- Creates `docs/licenses.md`: every tool and model with version, license and role. The technical report has to list every model, and SFS needs free licenses. PyMuPDF must not be in the final version.
- Checks that `SFS_DATA_DIR` in `.env` points to the dataset, and that git ignores `index/` and database files.
- Reuses the readers that already worked in the first attempt (branch `ingest-v1`): DOCX, PPTX, XLSX, SRT and the stock list.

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
- **Under 50 characters → the page goes to OCR in step 3.** The limit is 50 and not 0, because the 33 scanned ETA pages carry a stamped line like `ETA 23-0859-v2-2026-04-14 - page 6 of 38`. With "0 characters" they'd be missed, and that ETA is the current approval.

### 2d. Identical pages in different files (P4)
- Compares the text of every page with every other page.
- Same text (and more than 200 characters, so near-empty pages don't match) → **plus a picture check**: both pages are rendered as small images and compared, because two pages can share text but have a different drawing.
- Both match → the page is read **once**. The copy is recorded in `pages` with `reason = same_page`, `same_as_doc_id` and `same_as_page`.
- For the 2017 catalogue, the **whole book** is the main copy and the 14 chapter files point to it, because people cite "Catalogue 2017, p. 45".

### 2e. Languages (P5)
- **lingua-py** reads every page and gives a language and a confidence score (`pages.language`, `pages.language_confidence`).
- **Sure** and DE/EN/FR/IT → read.
- **Sure** and another language (Czech, Danish…) → skipped, `reason = other_language`. The values are the same in every language of a DoP, so nothing is lost.
- **Not sure** (drawings, number tables, mixed languages) → **always read**.
- **The small test runs first:** 3 DoPs and the isoweld-B manual. We look by eye at what would be skipped, and only then apply it everywhere.

### 2f. Warranties (P3)
- Groups the 227 files by base text: years (10/15/20), edition (04/2022, 10/2025, welding 12/2025), kind of product.
- Compares **every** file line by line with its base text.
- Only the product name and footer differ → the file isn't read by Docling; it goes into the warranty list (step 8).
- **Anything else** differs → the file is read fully, and it's reported.

### 2g. Repeated lines (P8)
- Finds lines that appear on **at least 3 pages and at least 60%** of the pages of the same document (e.g. "All information is non-binding…", "0769-CPR-VAS-00924").
- They're marked here and handled in step 4.

**Writes to:** `pages` (one row per PDF page: `decision`, `reason`, `language`, `char_count`…) and the first fields of `documents` (`doc_id`, `file_paths`, `sha256`, `status`, `note`).

**Done when:** every page has a decision, and every skip has a reason.

---

## Step 3: Read the content

**What it does:** extracts the real content from every file and page that step 2 marked "read".

### 3a. PDFs with Docling (prepares P7)
- Docling looks at each page like a person: it finds headings, paragraphs, tables and figures, and for tables it works out rows, columns and merged cells.
- Runs on the **GPU computer**. The same program also runs on a normal computer, just slower.
- Each document's result is **saved** (cache, under `index/`). A re-run only reads files that changed.

### 3b. Scanned pages with OCR (P6)
- The pages under 50 characters are read by Docling **with text recognition** (OCR).
- These pieces get `read_by = docling_ocr`, because OCR can misread numbers (`6,1` → `6.l`). Later steps know not to trust a number that only appears there.

### 3c. The other file types (P9, P14, P15, P16, P17)
- **DOCX** (python-docx): paragraphs, tables, **and headers and footers**, because the FR Info dates are often only in the footer (P17).
- **PPTX** (python-pptx): one piece per slide, with its speaker notes.
- **XLSX** (openpyxl): one piece per row. Column names are used only when the first row is **clearly** a header (P16).
- **SRT transcripts:** the per-word entries are grouped into passages of about 45–90 seconds, each with its start time. The 5 TXT copies and the 9 "no spoken narration" files are skipped (P9).
- **Stock list** `Plates.TXT`: one row per batch (material, best-before date, batch, quantity), with `doc_type = stock_list`, so search can leave it out of normal answers (P14).
- **Images:** a description built from the file name (`Application image. Substrate: Concrete. Products: FI-P-6,8, DT-6,3`). For FR Info images with meaningless names, the folder topic is used (P15).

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

### 4c. Broken characters (P7)
- `�` → `×` in product codes like `BS-6,1×300`.

### 4d. Repeated lines (P8)
- Each line found in 2g is stored **once** as `kind = repeated_text`.
- `page` = the first page where it appears; `location` = how often, e.g. `on 19 of 21 pages`.
- The copies on the other pages are dropped. The facts (certificate number, testing institute, date) stay, and search isn't flooded.

### 4e. Location of every piece
- PDFs: `page` + `bbox` (position on the page, `[left, top, right, bottom]` in PDF points, measured from the top left).
- Other files: `location` (`sheet=…;row=…`, `slide=3`, `00:01:05`).
- **No piece without a source.**

**Writes to:** `text_pieces` (final form: `kind`, `heading`, `text`, `page`, `location`, `bbox`, `order_no`, `read_by`).

**Done when:** tables are rows with column names, and no `�` is left in product codes.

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
- same certificate number: FM CoC 3019615 from **2005** → replaced by the one from **2022**
- same ETA number: ETA 23-0859 **v1 (2024)** in FR Infos → replaced by **v2 (2026)** in the ETA folder
- same exact product code + same kind of document + same language, with a newer version
- same warranty product + same years, edition 04/2022 → replaced by 10/2025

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
  - `none` → nothing fits, **"not documented"**, never a similar-looking product
- Used in this step **and** later by the RAG team for questions, so both sides spell codes the same way.

### 7b. Product list
- Master list from the **product sheets** (clean, one product each).
- Plus codes from the DoPs and the catalogue, with `has_product_sheet = 0`.

### 7c. Old and other names
- From FR Infos, e.g. `isotak260` → `IT260` (2016_006), old sleeve codes R48/RP48 (2017_011).

### 7d. Codes in every text piece
- Each text piece gets the codes it mentions, in standard spelling.

**Writes to:** `products`, `product_aliases`, `text_pieces.product_codes`, plus the file `src/common/codes.py`.

**Done when:** every product sheet product is in the list, and `codes.py` passes tests with the spellings above, including `BS-S-6,1` staying separate.

---

## Step 8: Warranty list (P3)

**What it does:** turns the 227 warranty files into a clear list instead of 227 near-identical texts.
- **`warranty_texts`:** the base texts (about 9). Each one's full text is read once by Docling (in step 3) from one example file.
- **`warranties`:** one row per warranty file: product, years, edition, kind of product, which base text.
- The citation points to the **product's own file**, not the example.
- Answers like "Is there a 20-year warranty for BS-6,1?" become an exact lookup: BS-6,1 has 10 and 15 years.

**Writes to:** `warranty_texts`, `warranties`.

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
    - leave `stock_list` out of normal answers

**Done when:** the RAG team has the database and the handover, and has confirmed it works for them.

---

## The database: `index/sfs.sqlite`

### `documents`: one row per file
| Column | Type | Meaning | Example |
|---|---|---|---|
| `doc_id` | TEXT | ID: first 16 characters of the file fingerprint | `a3f9c2e81b4d7f06` |
| `file_paths` | TEXT (list) | every place this exact file exists | `["Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf"]` |
| `sha256` | TEXT | full file fingerprint | `a3f9c2e8…` |
| `doc_type` | TEXT | kind of document | `product_sheet`, `dop`, `fr_info`, `catalogue`, `warranty`, `fm_certificate`, `eta`, `epd`, `hardboard`, `operating_instructions`, `image`, `transcript`, `stock_list`, `other` |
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
| `kind` | TEXT | type of piece | `paragraph`, `table_row`, `table`, `repeated_text`, `transcript`, `sheet_row`, `slide`, `image` |
| `heading` | TEXT or empty | section the piece belongs to | `Product Range` |
| `text` | TEXT | the content; table rows carry the column names | `Product code: BS-6,1×300 \| L mm: 300 \| PU: 500 \| Material no.: 2156413` |
| `language` | TEXT | from lingua-py | `EN`, `unclear` |
| `product_codes` | TEXT (list) | product codes in this piece, standard spelling | `["BS-6,1"]` |
| `read_by` | TEXT | which tool produced it | `docling`, `docling_ocr`, `python-docx`, `python-pptx`, `openpyxl`, `srt_reader`, `filename` |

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

### `warranty_texts`: the base texts
| Column | Type | Meaning | Example |
|---|---|---|---|
| `warranty_text_id` | TEXT | ID | `WD-15_2025-10_fastener` |
| `years` | INTEGER | 10, 15 or 20 | `15` |
| `edition_date` | TEXT | edition | `2025-10` |
| `product_kind` | TEXT | kind of product | `fastener`, `sleeve`, `stress_plate`, `welding` |
| `example_doc_id` | TEXT | the file Docling read fully; its text is in `text_pieces` | `c41a…` |

### `warranties`: one row per warranty file
| Column | Type | Meaning | Example |
|---|---|---|---|
| `doc_id` | TEXT | the product's **own** file, used in the citation | `88f2…` |
| `product_code` | TEXT | product | `BS-6,1` |
| `years` | INTEGER | 10, 15 or 20 | `15` |
| `edition_date` | TEXT | edition | `2025-10` |
| `product_kind` | TEXT | kind of product | `fastener` |
| `warranty_text_id` | TEXT | which base text | `WD-15_2025-10_fastener` |
| `is_latest` | INTEGER | 0 if a newer edition exists for the same product and years | `1` |

---

## Rules that always apply
- Never guess a value, never invent a date.
- Never commit documents, extracted text, the database or embeddings (SFS terms of use).
- Never use the test set (`practice_set/SFS_test_set_5`).
- Every skipped page or file has a recorded reason.
- Delete all data copies after the event unless SFS agrees otherwise in writing.

## Still open
1. **PyMuPDF first, then Docling, or Docling directly?** If PyMuPDF first: only for our own testing, and the first delivery waits for Docling.
2. **Speed test:** Docling on 20 pages, and a count of the pages that have tables.
