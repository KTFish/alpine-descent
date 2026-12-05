# Pitch outline: 10 slides, 7 minutes + 2 min Q&A

**Audiences:**
- **Stage 1, 15:00:** the SFS judge. He scores trust, architecture and measured numbers, and asked for 1–2 pages of architecture plus real findings.
- **Main jury, if we reach it:** 5 min. They score purposeful use of Apertus, rigour, value/cost, sovereign deployability, feasibility and the pitch.

**Timing:** about 40 s per slide; slide 3 (demo) gets about 90 s.

**Rule for every slide:** no real product codes or document content. Use placeholders such as "XX-4,8". The live pitch shows real answers on screen. The public demo video does too, so ask Nick first (see checklist §0).

---

### 1. Alpine Descent: an Apertus assistant that knows when not to answer
- SFS flat-roof fastening questions, answered from SFS's own documents
- Every answer cites document + page and ends with a "KI Konfidenz" line
- Built on Apertus v1.5 (8B, 70B, and our own LoRA on 8B)
- Headline number: +104.5 / 15 FP on 231 questions (C36), up from +8 / 27 FP at the first full run (C4)

*Speaker note:* One sentence of the problem, one of the promise: "A confident wrong answer is worse than none, so we built for that first."

### 2. The problem, in SFS's words
- A worker types the number from the box and asks "can I use this on wood?"
- 819 documents, in four languages, unstructured; yearly memos override older information
- False positives are not acceptable; a bot that refuses everything fails too
- About half the practice questions expect *no* answer: prices, traps, out of scope
- Users wait about 2 s before they think it is broken

*Speaker note:* Quote the brief. Earlier attempts failed on false positives, and that is the bar we set ourselves.

### 3. Live demo (about 90 s)
- **Lookup:** product + substrate + build-up → sleeve and fastener row with document + page, confidence High
- **Trap or out of scope:** an invented length, or a price question → a grounded "no" that points to the right place
- **Underspecified:** "can I use this on wood?" → it asks which product
- **Batch file:** xlsx in, xlsx out, with real `started_at` / `finished_at` / `duration_s`

*Speaker note:* Show the progress steps streaming in the UI. If the gateway is slow, switch to the recorded video. Keep the demo questions ready in a text file.

### 4. Architecture (one page)
- Gates in parallel: keyword rules · SQL premise check · Kev router · slot rules
- **Path A:** SQL fact tables → template answer (no model writes facts)
- **Path B:** BM25 retrieval → Apertus-8B writes quoted claims → each claim verified
- **Path C:** a grounded refusal or a clarifying question, from reviewed text in 4 languages
- Verify → translate → render in the SFS expert format, plus a final number check

*Speaker note:* Use the diagram from `docs/pipeline-full.md`, updated with Kev. Say where each part runs: SQLite and the app on CPU, Apertus at CSCS, Kev on a GPU.

### 5. How we keep false positives out
- **Numbers come from rows, never from generated text**
- **Claims:** each one needs a verbatim quote, and its numbers must be on the cited page
- **Judge:** two one-token Apertus-70B checks, "supported?" and "answers the question?"; a failed check drops the claim
- **Newest wins:** decided in the pipeline from document dates and supersession links, not by the LLM
- **Refusal:** only at p ≥ 0.90; "nonexistent" only when the table is validated and the code is on no page

*Speaker note:* This is the slide the SFS judge cares most about. Give one concrete example of a claim being dropped. Use placeholders, not real codes.

### 6. Apertus, used on purpose
- **Measured:** the 70B decodes at ≈10 tok/s, the 8B at ≈160 tok/s
- **So:** the 8B writes; the 70B makes only one-token decisions, which are as fast as the 8B
- **Kev:** our LoRA + pointer heads on Apertus-8B; the first adapter cost about $1.50 and 35 min to train
- **First adapter, held-out set:** beats the 70B router (category 0.889 vs 0.806; question type 0.826 vs 0.652)
- **Deployed adapter, same code, full run (C30):** Kev +82.0 / 20 FP vs the 70B router +71.5 / 22 FP; gate p95 1.03 s → 0.55 s

*Speaker note:* For the jury's "right tool for the task": we used the size that fits each step, and we fine-tuned Apertus where it paid off.

### 7. Results
- In about one day of building: **+8 → +92.5** (C4 → C32), FPs **27 → 18**, correct answers **26 → 53**, as of C32 (last committed eval)
- Latency: p50 **0.36 s**, p95 **1.96 s** (C32)
- 231 questions: 20 from SFS + 211 synthetic; test_5 never tuned on `[test_5 result]`
- Hidden set: `[C36 / final numbers]`
- Scoring: FP −3, correct +1, needless refusal −0.5 (stricter than accuracy)

*Speaker note:* Show the curve from `docs/eval-history.md`. Be upfront: runs vary by ±1–2 FP on identical code, which is why we read every FP by hand.

### 8. Real findings: what worked, what didn't
- **Worked:** fact tables first (−4.5 → +4.0 on the 20 practice questions); template answers 33 → 94 of 231
- **Worked:** asking back (correct clarifications 6 → 12); a live test loop (+34 → +78.5); committing only if FPs don't rise
- **Didn't:** dense retrieval with bge-m3 (−25 points, +10 FP, cut); 8B gates (wrongly refused up to 48 answerable questions)
- **Didn't:** wider answer paths (+11 answers, +7 FP); the 70B as writer (≈39 s per answer); JSON repair (more FPs, off)
- **Still open:** 18 FPs, too many needless "not documented" answers, writer variance

*Speaker note:* The SFS judge asked for exactly this. Spend real time on the failures; they show rigour.

### 9. Sovereign and deployable at SFS
- **Today:** Apertus is served by CSCS; every runtime model has open weights; no closed APIs at runtime
- **On-prem / air-gapped:** change one URL to a self-hosted Apertus (OpenAI-compatible, with logprobs), plus a local Kev
- **Build time:** CPU only, no model, no network; one SQLite file; re-run when new memos arrive
- **Azure / Databricks path:** ingest as a Databricks job; Apertus and Kev on GPU endpoints; the app as a container. Designed, not deployed
- **Cost:** most calls produce a single token; the 8B writes only for RAG questions

*Speaker note:* Be honest: we have not tested self-hosting, and an Azure Swiss region gives data residency but not Swiss jurisdiction. Confirm where the gateway and the Kev server are hosted before saying "Swiss" on stage.

### 10. Human oversight, and the next four weeks
- **Review mode:** SFS experts judge each answer; verdicts use the eval's scoring and are stamped with the code version
- Review results so far: `[review results]`
- **Next:** expert review sessions, a hard newest-wins filter, reranker + evidence threshold
- **Next:** OCR for image-only documents and packaging photos; an Azure/Databricks pilot
- **Ask:** a pilot with real field questions and an SFS expert reviewer

*Speaker note:* Close on trust: "It says 'not certain' when it isn't, and your experts can check every answer and its page."

---

## Q&A prep (likely questions)
- **Why not embeddings?** Measured: −25 points, +10 FP (C5). Product codes need an exact match, which BM25 gives.
- **Why not one big agent?** The 70B decodes at ≈10 tok/s, and SFS wants answers in about 2 s.
- **How do you know the timestamps are real?** See `batch.py`: the wall clock is taken around the full pipeline call, and the end time is taken in a `finally` block.
- **What if a new memo arrives?** Re-run ingest. Supersession links come from the memo text plus the curated table, which is checked row by row against the memo.
- **Is the eval biased?** Yes, partly. The synthetic set was generated from the same documents; we say so, and we keep test_5 untouched.
