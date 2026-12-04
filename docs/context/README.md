# Team brief — SFS Product Knowledge Assistant

**As of `d44ec57` (4 Dec 2026).** Event rules and the task, not the pipeline. How the pipeline works and why: [../decisions.md](../decisions.md); numbers: [../experiments.md](../experiments.md).

Start here. One page covering what we build, the rules, and how we're judged. Details: [`sfs-kickoff-requirements.md`](sfs-kickoff-requirements.md) and [`event/`](event/).

## Setup: getting the data
1. Get the zip: https://we.tl/t-kNrVE1Boqb4Vxx0g (valid until 10 Dec 2026), or ask Amine for a USB copy.
2. Unzip it **outside this repo**, e.g. next to it: `../data/SFS_HackApertus_Basel_2026/`. Read `DISCLAIMER_READ_FIRST.txt`.
3. `cp .env.example .env` and set `SFS_DATA_DIR` to that folder, plus `LLM_API_KEY` (the team key for the Keera gateway).

**Never commit the documents, text extracted from them, or embeddings/indexes built from them** (SFS terms). `.gitignore` blocks the usual paths, but check `git status` before you commit.

## The task
An **Apertus v1.5** assistant that answers SFS **flat-roof fastening** questions from **819 SFS documents** in DE/EN/FR/IT. The products are fasteners, sleeves (Tüllen) and stress plates, chosen per substrate: steel deck, concrete, wood, hardboard. Every answer cites **document and page**. When the evidence isn't there, it says **"not documented / not certain"**. It asks back when key inputs are missing and answers in the user's language. The target user is a construction worker who types a product number and asks "can I use this on wood?".

## Hard rules
1. **No false positives.** A confident wrong answer is the worst outcome. But a bot that refuses most questions also fails. About half the practice questions expect **no answer** (out of scope, price or web-shop info, traps).
2. **Newest document wins** on conflicting info. The yearly FR Infos supersede older docs. Resolve this in the pipeline from document dates and versions, not by asking the LLM.
3. **Answer only from the provided documents.** No internet at runtime.
4. **Runtime models:** Apertus does the core task. Other models only if they are **open-weights**, for supporting tasks (embeddings, reranker, OCR). No closed APIs at runtime. The technical report lists every model with its version and role.
5. **Timestamps in the batch output must be real measurements.** The SFS judge reads the code.

## How we're judged
- **SFS pitch (5 Dec, 15:00, 7 min + 2 min Q&A).** SFS hands us about 10 hidden questions as an xlsx/json/xml file. We run them in **batch mode** and return a file with question, answer, sources, `started_at`, `finished_at` and `duration_s`. They score answer correctness, source-reference accuracy, uncertainty handling and response time. We show 1–2 pages of architecture plus real findings (what worked, what didn't).
- **City Final (top 2 per challenge, 17:30, 5 min).** Main Jury criteria: purposeful use of Apertus, technical rigour, value/cost/scale, sovereign deployability, feasibility, pitch. See [`event/main-jury-awards.md`](event/main-jury-awards.md).
- **Bonus points:** image/OCR input; a deployment path to SFS's internal cloud (Microsoft Azure; Databricks is a plus); UX that shows progress within about 2 s.

## Answer format (matches the SFS expert answers in `practice_set/SFS_extra_training_set_10.*`)
```
<answer with inline citations, e.g. (Flachdach-Katalog 2025, p. 192) / (Product Sheet FI-R-20, p. 3)>
<optional clarifying question, e.g. "What is the build-up thickness (CL)?">
KI Konfidenz: Hoch | Mittel | Niedrig        (EN: AI Confidence: High | Medium | Low)
```

## Practice sets (`practice_set/`)
- `SFS_training_set_10` (develop and tune on it) and `SFS_test_set_5` (**evaluate only, never tune on it**) have `Expected result` (Answer / No answer / Clarifying question), `Category`, `Must-have facts`, `Must not say` and `Source of truth`. Use these fields for automatic eval.
- `SFS_extra_training_set_10`: 10 more real questions with expert-reviewed answers.

## Model access
Keera gateway (OpenAI-compatible), configured in `.env`:
`apertus-v1-5-8b`, `apertus-v1-5-70b` (tool calls), and `-thinking` variants of both (reasoning, no tool calls). See [`event/inference-access.md`](event/inference-access.md).

## Deadline
**Sat 5 Dec 2026, 14:30 CET**, on sprintd: public repo URL, demo video ≤ 2 min, and a ZIP with the pitch deck (PDF, ≤ 10 slides) and the technical report (PDF, ≤ 6 pages). Form fields: [`event/sprintd-submission-form.md`](event/sprintd-submission-form.md).
