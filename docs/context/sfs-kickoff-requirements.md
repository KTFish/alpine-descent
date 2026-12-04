# SFS kickoff, 4 Dec 2026: requirements & takeaways

**As of `d44ec57` (4 Dec 2026).** Sections 1–8 are meeting notes and stay as recorded. Only the checklist at the end is updated with the build status.

Our notes from the SFS challenge kickoff with the SFS mentor. The short version is in [README.md](README.md).

## 1. Final test (5 Dec, at the SFS pitch): build for this first
- At our SFS pitch, SFS hands over **about 10 hidden questions**, probably as a link to a file: Excel, JSON or XML ("I can also do a JSON").
- We run them **through our pipeline in batch** and send back **one file** while we present. SFS scores it in parallel with judge agents and a manual review.
- Each row needs: **the question as given, our answer, sources, and timestamps (generation start and end, i.e. the time per answer)**.
- **The timestamps must be real.** SFS will read our GitHub code and notices hard-coded or simulated timing ("transparency and fairness").
- So we need **two ways in**:
  1. a **chat UI** for the demo,
  2. a **batch mode**: upload a file and download the answers (CLI or UI).

## 2. What is scored (4 metrics)
1. Answer correctness
2. Source-reference accuracy: always show where the answer came from (document and page, several sources if used)
3. Handling of uncertainty
4. Response time

### Uncertainty: the core of the challenge
- **False positives are not acceptable.** A false positive is answering with data that is wrong or hallucinated, e.g. a worker types a product number and asks "can I use it on wood?". Saying "70 % sure, try it" is unacceptable.
- **The answer must be deterministic: yes or no.** If confidence is not high enough: **"I don't know / I'm not certain / more information is needed"**. This is a hard requirement, not a nice-to-have.
- **False negatives are tolerated** (the info exists but the bot says it didn't find it), **but a bot that answers "not provided" to most questions fails.**
- Previous projects at SFS were stopped because developers couldn't eliminate false positives and negatives. Data quality is the biggest challenge.
- Extras are welcome: guide the user towards the answer, or probability- or verification-based confidence. SFS said they would be curious to see this.

### Practice sets confirm this
- Training set (10): 4 Answer, 3 No answer (refusal / out of scope), 2 No answer (web shop / secondary source), 1 clarifying question.
- Test set (5): 2 Answer, 1 web shop, 1 refusal, 1 **Trap**.
- So **about half of the questions expect no answer**. Refusal precision matters as much as answer quality.
- The training set has `Must-have facts`, `Must not say` and `Source of truth` fields, so we can build our own automatic eval on them.
- **The answer style SFS experts use** (extra training set): the answer with inline citation `(Flachdach-Katalog 2025, p. 192)` / `(Product Sheet FI-R-20, p. 3)`, then a clarifying question if needed (e.g. "What is the build-up thickness (CL)…?"), then a last line **`KI Konfidenz: Hoch | Mittel | Niedrig`** (`AI Confidence: High` in EN), in the user's language.

## 3. Response time
- No hard target. It will be measured tomorrow, and "the best teams will be the fastest".
- Users tolerate about **2–2.5 s** before they think it's broken. Show progress (streaming, "searching… / checking…" steps). An agent that reads every document per question and takes minutes is "not the solution we are looking for".
- Even a great system at 10 min per answer loses.

## 4. Data facts from SFS
- 800+ documents, more than 1 GB, multilingual: catalogues, EU certification documents (DoPs, ETAs) with technical parameters per sleeve and fastener, and **yearly internal memos (FR Infos) that change or supersede earlier info**.
- **Conflicting information is expected. Rule: the newest document wins.** Implement this in the pipeline (doc dates and versions as metadata). Don't leave it to Apertus to decide.
- Answer **only from the provided data**. No internet lookups at runtime.
- He gave no extra structure on purpose: "unstructured files in folders" is the real-world problem.
- Domain: flat-roof fastening. Fasteners (about 21 types, different lengths, some with reverse threads) plus **sleeves (Tüllen)** plus **stress plates (Lastverteilteller)**, combined per substrate (steel deck, concrete, wood, hardboard), insulation and membrane. Typical questions: which fastener fits which sleeve, which substrates are allowed, which length for a given build-up, load and wind resistance.
- **Target user: a construction worker or technical person** who doesn't know the products by heart, often types the product number or name from the packaging.

## 5. Input / output scope
- **Minimum: text in, text out.** That is what the question sets test.
- **Bonus points:** OCR or images (e.g. a photo of a screw or label). No physical screws will be provided; use the images (FR Images folder).

## 6. Models & deployment
- Apertus must be **the main part**. Other **open-source** models may be combined with it (embeddings, reranker, OCR, …). Closed models are allowed for development only, not in the product.
- The SFS mentor has tested Apertus and knows its limits: "it would be a little optimistic to expect you can solve this only with Apertus". He's curious how far we can push it as the main or only LLM.
- **"Local" means SFS's own internal cloud or intranet**, not necessarily a laptop. **SFS runs on Microsoft Azure.** A design that can **migrate to their internal cloud** (and Databricks) is a bonus.
- **No hard VRAM limit** (there was one initially, then it was dropped). Calling Apertus via the API is fine, but explain the architecture and how it would run locally.

## 7. Presentation (SFS pitch)
- **1–2 pages of architecture and pipeline**, plus **real findings: what worked and what didn't**.
- SFS wants to see **our logic and ideas**, not just "a chatbot with Claude in the back".
- "Seems easy, it's not." Smart people who tried to "solve it in a day" or vibe-code it failed 9 times out of 10. SFS already has several internal solutions and is looking for better ones.

## 8. SFS context (for framing value)
- SFS Group: about 13,000 employees in 60 countries, HQ in Heerbrugg (CH), publicly listed. Premium products: "a building that must stand for 50 years".
- The idea for this chatbot came bottom-up from SFS end users.

## Design implications (our checklist)
- [x] Batch runner: file (xlsx/json/xml) in, file out with question, answer, sources, `started_at`, `finished_at`, `duration_s`, measured for real (`batch.py`)
- [x] Chat UI with streaming and progress steps (`server.py` + `web/`, Server-Sent Events). Time to first feedback not yet measured.
- [ ] Hybrid retrieval: exact codes + BM25 and document metadata are built. Multilingual embeddings (bge-m3) were measured and cut (C5, see `docs/decisions.md` §4); an English rewrite of the question covers part of the cross-language gap.
- [ ] "Newest wins" (partial): superseded documents are demoted and supersession notes are cited; a filter within a document family is not built.
- [x] Grounded answer with a citation per claim (doc and page) and per-claim verification; unsupported claims are dropped
- [x] Explicit refusal paths: out of scope, price or web-shop info, not documented, and clarifying questions for missing product, substrate or build-up
- [x] Confidence line in the user's language, computed from verification signals, not from the model's own guess
- [x] Self-eval on the training, extra and synthetic sets with must-have / must-not-say checks (`docs/experiments.md`)
- [ ] Architecture slide: Apertus core, open-weights helpers only, path to Azure / internal cloud
