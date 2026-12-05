# sprintd form: draft texts

## Project title (suggestions)

1. **Alpine Descent: SFS flat-roof assistant that knows when not to answer** (recommended)
2. Alpine Descent: Apertus answers from the documents, with page and confidence
3. Alpine Descent: SFS Flat-Roof Fastening Assistant

## Description (~350 words, four parts in the required order)

**1. The problem, in SFS's words.**
A worker types a product number from the packaging and asks "can I use this on wood?". The answer must come from 800+ unstructured SFS documents in four languages. Yearly FR Info memos change older information, so the newest document wins. False positives are not acceptable: if unsure, the bot says so or asks for the missing input. But a bot that answers "not provided" to most questions fails too. Every answer cites document and page, within about 2 seconds.

**2. Our solution.**
We built an Apertus v1.5 assistant that treats a confident wrong answer as the worst outcome. Fact tables extracted from the PDFs answer the lookups. Retrieval with claim-by-claim verification answers the rest. Gates refuse out-of-scope questions and ask back when the product, substrate or build-up is missing. Answers come in the user's language, in the SFS expert format, with a "KI Konfidenz" line.

**3. How it works (real vs mocked).**
- **Gates:** a fine-tuned Apertus-8B router (LoRA, "Kev") classifies each question in one call.
- **Path A, lookups:** answered from validated SQLite tables.
- **Path B, everything else:** Apertus-8B writes quoted claims from BM25-retrieved pages. Deterministic checks and one-token Apertus-70B checks drop every claim the cited page does not support.
- **Newest wins:** decided from document dates and supersession links, not by the LLM.

All of this is real. Apertus runs at CSCS and Kev on our own GPU server. Batch timestamps are measured, not simulated. Our eval has 231 questions: 20 SFS practice questions plus 211 synthetic ones. On it, the score went from +8 to +92.5 and false positives from 27 to 18, with a median latency of 0.36 s, as of C32 (last committed eval). `[C36 / final numbers]`

Nothing in the demo is mocked. Not built yet: OCR and image input, and the Azure/Databricks deployment, which is designed but not deployed.

**4. Next four weeks.**
- Sit with SFS experts in our built-in review mode and turn their verdicts into fixes.
- Enforce newest-wins as a hard filter, not only a demotion.
- Add the reranker with an evidence threshold.
- Add OCR for image-only documents and packaging photos.
- Deploy on SFS's Azure/Databricks with self-hosted Apertus.

## README note: AI tools and template (paste into README)

> **Template and AI tools.** This repo started from the HackApertus SFS template (github.com/HackApertus/basel-sfs). We wrote the code with an AI coding assistant, Claude Code (Claude Opus 5.5), during development. Claude Opus 5.5 also generated our synthetic eval questions and the labels for the Kev router training data. No closed model runs at runtime: answers use only Apertus v1.5 (8B, 70B and our LoRA on 8B). `[add any other AI tools teammates used]`
