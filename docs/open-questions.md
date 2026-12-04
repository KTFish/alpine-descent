# Open questions

Last update: 2026-12-04. Owner: Amine. Answers go inline, with date and source.

## For Nick (SFS), via Discord on Sat 5 Dec, 10:00–12:00

We use the defaults in brackets until he answers.

1. **Partial answers.** If the bot gives the documented part and then asks a clarifying question (e.g. for the build-up thickness), does that count as correct in batch scoring? *(Default: yes, this is the expert style.)*
2. **Question mix.** Will the hidden ~10 questions have a mix like the practice sets: about half no-answer, plus traps and a clarifying question? *(Default: yes.)*
3. **Output format.** Which file format and column names does he want back? Is one "sources" column with `document, page; document, page` enough? *(Default: xlsx + json with `id, question, answer, sources, confidence, started_at, finished_at, duration_s`.)*
4. **Newest wins across document types.** Does newest-wins also apply between document types, e.g. a newer catalogue against an older technical memo? *(Default: yes, by effective date. Superseded documents are demoted and flagged.)*
5. **Parallel batch.** May we answer the batch questions in parallel, if each question has its own real timestamps? Is there a gateway rate limit at 15:00? *(Default: sequential.)*
6. **Page numbers.** Should citations use the printed page number or the PDF page index when they differ (cover pages, multi-language manuals)? *(Default: printed page.)*
7. **Confidence label in FR/IT.** How should the confidence line read in French and Italian, and what level should a refusal carry? *(Default: "Confiance IA: Élevée/Moyenne/Faible", "Confidenza IA: Alta/Media/Bassa"; refusals are High, because we are sure the information isn't documented.)*
8. **Load values.** Are pull-out/pull-through values from the approval annex in scope for answers? *(Default: we state where the values are documented but quote a number only from a row a person has checked.)*

## Internal

- [x] How to switch on thinking on the gateway: `-thinking` models think by default. 70B puts its reasoning between `<|inner_prefix|>` and `<|inner_suffix|>` in the content (about 8 s); 8B returns a separate `reasoning` field (about 1.3 s).
- [x] Gateway concurrency: 12 parallel 70B calls took 2.4 s wall time with no errors (4 Dec).
- [ ] OS and GPU of the 32 GB PC. It decides whether Apertus-8B can run locally for the probe and LoRA research.
- [ ] Hosting the reranker: the 4070 laptop (friend's) or the Precision (P620, 4 GB, fp16 fits).
- [ ] Does the distribution of the synthetic eval set match Nick's questions? Compare after the Discord answers.
- [ ] Jan: merge path for PR #3 + the proposed gate changes (split categories, add FR, `LLM_*` env vars, shorter timeout, `.cache/` out of git).
