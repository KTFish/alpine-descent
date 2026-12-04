# Research resources

The papers and docs behind [the architecture](sota-rag-architecture.md), one line each on what we take from them. Each was opened and checked on 2026-12-04. Use them for the pitch ("why we built it this way").

## Models and tools we use

| Source | What we take from it |
|---|---|
| **Apertus** — Project Apertus, *Apertus: Democratizing Open and Compliant LLMs for Global Language Environments*, arXiv 2025. [arxiv.org/abs/2509.14233](https://arxiv.org/abs/2509.14233) · models: [8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B), [70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) | The required core model (gate, answer, judges). Model cards need a login. |
| **Docling** — Auer et al., *Docling Technical Report*, arXiv 2024. [arxiv.org/abs/2408.09869](https://arxiv.org/abs/2408.09869) · [chunking docs](https://docling-project.github.io/docling/concepts/chunking/) · [formats](https://docling-project.github.io/docling/usage/supported_formats/) | Fallback parser for tables that PyMuPDF gets wrong (table-structure model). MIT licence. |
| **BGE-M3** — Chen et al., *M3-Embedding*, arXiv 2024. [arxiv.org/abs/2402.03216](https://arxiv.org/abs/2402.03216) · [model](https://huggingface.co/BAAI/bge-m3) | Multilingual embeddings (100+ languages, 8k tokens), so a French question finds a German page. MIT licence. |
| **bge-reranker-v2-m3** — BAAI model card. [huggingface.co/BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3) | Light multilingual reranker. Apache-2.0. |
| **BM25S** — Lù, *BM25S: Orders of magnitude faster lexical search via eager sparse scoring*, arXiv 2024. [arxiv.org/abs/2407.03618](https://arxiv.org/abs/2407.03618) | Fast BM25 in Python (up to 500× faster than the most popular Python BM25 library). |
| **PDF.js** viewer options. [wiki](https://github.com/mozilla/pdf.js/wiki/Viewer-options) · [`search`/`phrase` hash](https://github.com/mozilla/pdf.js/blob/master/web/pdf_link_service.js) | `#page=N&search=<quote>&phrase=true` opens the page and highlights the quote. |
| **PyMuPDF** `Page.search_for`, `Page.add_highlight_annot`. [docs](https://pymupdf.readthedocs.io/en/latest/page.html) | Main PDF parser (text per page, tables, positions) and exact quote position for the box highlight. AGPL licence: fine for open-source hackathon code, SFS production needs a commercial licence or pdfplumber (MIT). |

## Retrieval

| Source | What we take from it |
|---|---|
| **RRF** — Cormack, Clarke, Büttcher, *Reciprocal Rank Fusion outperforms Condorcet and individual Rank Learning Methods*, SIGIR 2009. [PDF](https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf) | Merge BM25, code and vector results with `Σ 1/(60 + rank)`; needs no score tuning. |
| **Contextual Retrieval** — Anthropic engineering post, 2024 (not peer-reviewed). [anthropic.com/news/contextual-retrieval](https://www.anthropic.com/news/contextual-retrieval) | Adding context to each chunk cut retrieval failures by 35–67%. We do a cheap version: a metadata header per chunk. |
| **Lost in the Middle** — Liu et al., TACL 2023. [arxiv.org/abs/2307.03172](https://arxiv.org/abs/2307.03172) | LLMs use the start and end of a prompt best, so the strongest chunks go first and last. |

## Gate and clarifying questions

| Source | What we take from it |
|---|---|
| **Adaptive-RAG** — Jeong et al., NAACL 2024. [arxiv.org/abs/2403.14403](https://arxiv.org/abs/2403.14403) | A small model routing questions before retrieval: the basis for the Apertus-8B gate. |
| **CLAMBER** — Zhang et al., ACL 2024. [arxiv.org/abs/2405.12063](https://arxiv.org/abs/2405.12063) | LLMs are bad at noticing ambiguous questions, so code, not the LLM, decides when to ask back. |

## Uncertainty and abstaining

| Source | What we take from it |
|---|---|
| **Sufficient Context** — Joren et al., arXiv 2024. [arxiv.org/abs/2411.06037](https://arxiv.org/abs/2411.06037) | With too little context, models often answer wrongly instead of abstaining. A sufficiency check raised correct answers among answered ones by 2–10%. Basis for our evidence check and the `sufficient` field. |
| **CRAG** — Yan et al., arXiv 2024. [arxiv.org/abs/2401.15884](https://arxiv.org/abs/2401.15884) | A light evaluator grades retrieval quality before generation; our reranker threshold plays that role. |
| **Can LLMs Express Their Uncertainty?** — Xiong et al., ICLR 2024. [arxiv.org/abs/2306.13063](https://arxiv.org/abs/2306.13063) | LLMs are overconfident when they state their own confidence, so KI Konfidenz comes from our checks. |
| **Conformal Factuality** — Mohri, Hashimoto, arXiv 2024. [arxiv.org/abs/2402.10978](https://arxiv.org/abs/2402.10978) | Drop unsupported claims and keep the rest, instead of refusing the whole answer. |

## Citations and verification

| Source | What we take from it |
|---|---|
| **ALCE** — Gao et al., *Enabling Large Language Models to Generate Text with Citations*, EMNLP 2023. [arxiv.org/abs/2305.14627](https://arxiv.org/abs/2305.14627) | Even the best models lacked full citation support about half the time, so every citation must be checked. |
| **Attribute First, then Generate** — Slobodkin et al., ACL 2024. [arxiv.org/abs/2403.17104](https://arxiv.org/abs/2403.17104) | Pick the source quotes first, then write the claim: our claims-with-quotes format. |
| **Replacing Judges with Juries (PoLL)** — Verga et al., arXiv 2024. [arxiv.org/abs/2404.18796](https://arxiv.org/abs/2404.18796) | A panel of smaller judges beat one big judge at about 7× lower cost. Their panel mixed model families; ours splits one model into narrow checks. |
| **Judging LLM-as-a-Judge** — Zheng et al., NeurIPS 2023. [arxiv.org/abs/2306.05685](https://arxiv.org/abs/2306.05685) | Judges are biased by position and length, so we use short yes/no questions. |
| **LLMs Cannot Self-Correct Reasoning Yet** — Huang et al., ICLR 2024. [arxiv.org/abs/2310.01798](https://arxiv.org/abs/2310.01798) | "Check your own answer" without evidence doesn't help, so our judges always get the quotes. |

## Conflicting documents

| Source | What we take from it |
|---|---|
| **Knowledge Conflicts for LLMs: A Survey** — Xu et al., arXiv 2024. [arxiv.org/abs/2403.08319](https://arxiv.org/abs/2403.08319) | LLMs handle contradicting sources inconsistently, so "newest wins" is a rule in code. |

## Evaluation

| Source | What we take from it |
|---|---|
| **RGB** — Chen et al., *Benchmarking Large Language Models in Retrieval-Augmented Generation*, AAAI 2024. [arxiv.org/abs/2309.01431](https://arxiv.org/abs/2309.01431) | Tests a RAG system's ability to refuse when the answer isn't there ("negative rejection") and to handle wrong sources: the same failure types SFS scores. |
