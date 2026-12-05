# Open questions

**As of `d44ec57` (4 Dec 2026).** Owner: Amine. Answers go inline, with date and source.

## For Nick (SFS), via Discord on Sat 5 Dec, 10:00–12:00

We use the defaults in brackets until he answers.

1. **Partial answers.** If the bot gives the documented part and then asks a clarifying question (e.g. for the build-up thickness), does that count as correct in batch scoring? *(Default: yes, this is the expert style.)*
2. **Question mix.** Will the hidden ~10 questions have a mix like the practice sets: about half no-answer, plus traps and a clarifying question? *(Default: yes.)*
3. **Output format.** Which file format and column names does he want back? Is one "sources" column with `document, page; document, page` enough? *(Default, as `batch.py` writes it: xlsx + json with `id, question, answer, sources, confidence, route, started_at, finished_at, duration_s, error`.)*
4. **Newest wins across document types.** Does newest-wins also apply between document types, e.g. a newer catalogue against an older technical memo? *(Default: yes, by effective date. Superseded documents are demoted and flagged.)*
5. **Parallel batch.** May we answer the batch questions in parallel, if each question has its own real timestamps? Is there a gateway rate limit at 15:00? *(Default: sequential; `batch.py --workers` defaults to 1.)*
6. **Page numbers.** Should citations use the printed page number or the PDF page index when they differ (cover pages, multi-language manuals)? *(Default: printed page in the citation label; the chat UI link opens the PDF page.)*
7. **Confidence label in FR/IT.** How should the confidence line read in French and Italian, and what level should a refusal carry? *(Default: "Confiance IA: Élevée/Moyenne/Faible", "Confidenza IA: Alta/Media/Bassa"; out-of-scope refusals are High, because we are sure the question is out of scope; "not documented" answers and clarifying questions are Low (`paths/refusal.py`).)*
8. **Load values.** Are pull-out/pull-through values from the approval annex in scope for answers? *(Default: we state where the values are documented but quote a number only from a row a person has checked.)*

## Internal

- [x] How to switch on thinking on the gateway: `-thinking` models think by default. 70B puts its reasoning between `<|inner_prefix|>` and `<|inner_suffix|>` in the content (about 8 s); 8B returns a separate `reasoning` field (about 1.3 s).
- [x] Gateway concurrency: 12 parallel 70B calls took 2.4 s wall time with no errors (4 Dec).
- [ ] Reranker: no GPU service measured yet, so `use_reranker` stays off.
- [ ] `use_dense` defaults to True in `config.py` although dense was cut (C5). Flip the default, or always run with `SFS_FLAG_USE_DENSE=0`.
- [ ] Does the distribution of the synthetic eval set match Nick's questions? Compare after the Discord answers.
- [ ] Jan's gate (`src/gate.py`) is in this branch, but PR #3 is still open. The gate still reads `KEERA_GATEWAT_TOKEN` instead of the `LLM_*` variables, and `.cache/eval_gate_cache.json` is still tracked. His V2 two-stage gate is on `main`, not merged here, and not yet measured on the 231 questions.
