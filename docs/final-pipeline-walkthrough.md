# Kev-gated hybrid RAG: the final pipeline in plain words

One page to present from. Diagram: [final-pipeline-diagram.pdf](final-pipeline-diagram.pdf), or the Pipeline panel in
the chat. Numbers: [cross-pipeline-results.md](cross-pipeline-results.md).

## The idea in one sentence

**A safety front end decides whether a question may be answered at all and, if the answer is a number from a table,
reads it from the table directly; only the open questions go to document search, and there the best search of the
team (Ghassen's) finds the pages, Apertus writes, and every statement is checked against its source.**

## Where the code is

- Front end, SQL tables, templates, checks, our search: `src/sfs_assistant/`.
- Ghassen's ingestion (builds his index): `src/ingest/` + `src/common/`, docs in `docs/ghassen-ingest-*.md`,
  dependencies `uv sync --extra ingest`. His index covers all 819 files: 588 read, 147 skipped on purpose (FR Info
  attachments such as the 2017 catalogue and old ETAs, DoP pages in other languages, subtitles without speech).
- Ghassen's retrieval and writer: branch `ghassen/full-pipeline`, served to our search by
  `src/sfs_assistant/engines/services/ghassen_service.py` (`/retrieve`).

## Who built what

| Part | Built by | What it does |
|---|---|---|
| Ingestion + index (search side) | Ghassen | reads all 819 files with Docling + OCR, one chunk per table row, removes duplicates, newest version wins, BGE-M3 vectors |
| Retrieval | Ghassen (+ ours) | BM25 + BGE-M3 + bge-reranker on his index, merged with our product-page and BM25 lists |
| Fact tables (SQL) + front end | Amine | product codes, lengths, material numbers, sleeves, substrates, replacements, warranties as tables; the gates, the router, the templates, the checks |
| Kev router | Amine | Apertus-8B with our LoRA: is the question in scope, what kind, is it vague (~0.1 s) |
| Benchmark | Jakob | 108 labelled questions with his scorer; it found 3 wrong answers in our templates, now fixed |
| Product benchmark | Jan | 34 material-number questions |

## What happens to one question, step by step

1. **Understand the question.** Language, product codes (`BS-6,1×300`, `RP75 in 380`), material numbers and the "slots"
   a fastening answer needs: substrate (steel, concrete, wood…), build-up thickness, system.
2. **Two checks run at the same time** (no keyword lists: since 14:55 Kev's category decides price, web-shop, wind-load and third-party refusals; measured without loss).
   - *Does the product exist?* A SQL lookup: is this code, this length, this variant in the tables? Was it replaced?
   - *Kev router*: our fine-tuned Apertus-8B (LoRA + pointer heads, `alpine-descent/sfs-kev-apertus8b`), **self-hosted on
     the team's GPU server and reached over an SSH tunnel** (port 8009). One call, about 0.1 s: category, question
     type, too vague? Two more scope checks with Apertus-8B on the gateway (Jan's tool call, an A/B logprob check)
     run alongside. If the tunnel is down, the Apertus-70B router on the gateway takes over.
3. **Choose the path.**
   - Product, length or variant does not exist → **"not documented"** plus the documented range and the nearest
     lengths. This is the trap answer: Nick's questions contain such traps.
   - Something essential is missing ("which screw for my roof?") → **ask back** (substrate? build-up thickness?).
   - Material number, lengths, which sleeve for which thickness, setting depth, pre-drilling → **read from the SQL
     tables** (about 25 templates). No model invents a number here.
   - "Is X still available?" / warranty → from the replacement and warranty tables.
   - Everything else → **document search** (next step).
4. **Search** (only for the open questions): our lists (product pages, BM25 in the question's language and in English)
   **plus Ghassen's list** (his index, BGE-M3 + reranker), merged; the newest document version wins; top 8 pages.
   If Ghassen's service is unreachable, our lists carry on alone.
5. **Write.** Apertus-8B writes short statements as JSON: text, which page it comes from, the quote that proves it.
6. **Check every statement.** The quote must be on the page; every number and code must be on the page;
   Apertus-70B confirms that the page supports the statement. A statement that fails is dropped. If nothing is left:
   "not documented" plus the support pointer. Then guards: does the statement fit the asked membrane, substrate, brand?
7. **Answer** in the question's language, in the SFS experts' format: citations as (document, page) and
   "KI Konfidenz: Hoch / Mittel / Niedrig".

## Why this shape

- **No false positives first.** The other pipelines always search and write; on Nick-style questions they gave 58–95
  wrong answers out of 231. The front end and the tables bring ours to single digits.
- **Speed.** Most questions never reach a large model: median 0.3 s, 95 % under 2 s.
- **Ghassen's search where it helps.** It finds the right page first in 63 of 87 cases against 29 for ours alone.

## Models (all open weights)

| Model | Role |
|---|---|
| Apertus-v1.5-70B | checks that a page supports each statement; fallback router |
| Apertus-v1.5-8B | writes statements, English rewrite for search, translation |
| Apertus-v1.5-8B + our LoRA (Kev) | router, self-hosted on the GPU server (SSH tunnel) |
| BGE-M3 | Ghassen's embeddings |
| bge-reranker | Ghassen's reranker |
| Docling (+ OCR) | Ghassen's document reading |

## What to say about limits

- Ghassen's embedder and reranker run on a GPU server reached over a tunnel; without it, the pipeline falls back to
  our search. In SFS's Azure the same models run on one GPU next to the app.
- A few questions are still answered from documents where an expert adds a nuance (the ETA page count: v1 has 32
  pages, v2 has 38).
