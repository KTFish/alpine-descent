# SFS ingestion handover

The working SQLite database is `index/sfs.sqlite`. The Phase 7 review decisions are applied to the selected tables, citations, product naming and supersession links. The database, chunks, vectors and source PDFs are private project data.

## Rebuild the product and version metadata

Use these commands from a checkout with an approved manifest, the full compute-node artifacts, and Phase 4 pieces in SQLite.

```powershell
uv run --locked python -m src.ingest.build --phase 5
uv run --locked python -m src.ingest.build --phase 6
uv run --locked python -m src.ingest.build --phase 7
```

Phase 7 returns a failing status when the cited-page evidence checks are incomplete and writes its findings to `index/reports/phase7.md`.

## Build the v3 dense index

1. Copy the reviewed v2 SQLite database into a private staging directory. Run `uv run --locked python -m src.ingest.index_v3 --index <staging directory>` to validate Phase 7, compile v3 chunks and write the ordered embedding input.
2. On an authorized private GPU, run `python embedding_worker.py embedding-input.jsonl <local BGE-M3 checkpoint> --schema-version 3` in a private working directory. The worker loads BAAI/bge-m3 locally and writes the matrix, IDs and metadata.
3. Verify the staged vector output against the staged database before publishing the bundle together. `src.ingest.embedding.verify` checks the schema version, checkpoint, input fingerprint, vector IDs, dimensions and norms.
4. Run `uv run --locked python -m src.ingest.facts_v3 --db <v3 database>` to populate the additive generation fact tables. The embedding input stays identical when the fact tables are rebuilt.

## Retrieval contract

- Use `src/common/codes.py` with the product and alias tables. An exact match narrows retrieval and an ambiguous code carries multiple candidates. Search both spellings of each source-backed RP48, RP50 and RP75 suffix pair and quote the spelling in the cited source. Continue text search for an unknown code.
- Apply document, language and product preferences to the source occurrences in `chunk_copies`. A canonical chunk's product codes are the union across its source occurrences.
- Filter current answers with `documents.is_latest = 1` and current warranty lookups with `warranties.is_latest = 1`. Follow `superseded_by` for the replacement and keep older sources available for explicit historical questions.
- Use `product_changes.checked_by_hand = 1` when applying change records to an answer.
- Preserve every corpus-relative source path and the page, location, bounding box, heading path, language, and extraction method for citations. Prefer the user's language and retain cross-language fallback.
- Dense search and BM25 use `chunks.searchable = 1`. Whole tables that have indexed rows remain available for answer context. The vector IDs match the searchable canonical chunk IDs in `rowid` order.
- Use `chunks.section_id` with `ORDER BY rowid` for canonical reading order. To build the complete passage around a chosen source occurrence, join `chunk_copy_context` and `chunk_copies` on both IDs, then select that occurrence's `section_id` and sort by `order_no`. This also reconstructs sections across adjacent pages where repeated facts were canonicalized to another document.
- The compiled headers retain section names and table titles. Adjacent paragraphs share chunks only within their source page and heading block.
- Chunk language tags contain one language where source metadata or page text supports it. Unknown language is stored as NULL. The file hashes in `index/embedding-checkpoint-files.json` reproduce the model revision in `vectors.meta.json`.
- When sources disagree, prefer newer dated evidence. If both are undated, report the uncertainty. A number found only in `docling_ocr` is capped at medium confidence.

## Evidence and open reviews

- `index/reports/retrieval-ingest-v3.md` records the v3 rebuild counts, source locations, validation and fact-table coverage.
- `index/retrieval-ingest-v2-backup` contains the matching v2 database, matrix, IDs and metadata for a reader using the v2 contract.

- `index/reports/phase5.md` records the approved product changes with their circulars, dates and excerpts.
- `index/reports/phase6.md` shows the exact supersession links and the signed-off FM decisions.
- `index/reports/phase7.md` has the database checks and the results for all 20 practice questions. Three have no positive fact with a cited page. The Aquapanel-specific plate claim remains unsupported.
- `index/reports/phase4-table-sample.html` provides the source pages beside the selected tables. ETA page 33 remains held. Missing text, skips and warranty outliers are documented in the ingest reports.
