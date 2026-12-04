# Experiment log

Every run is listed here with commit, config, metrics and latency. Raw per-item outputs stay local in `../data/derived/runs/`, because they contain SFS content. Metrics are explained in `src/sfs_assistant/eval/`.

Score: FP −3, correct answer or correct refusal +1, needless refusal or clarification −0.5. **Target: 0 false positives, p50 < 5 s, ceiling 20 s.**

## Infrastructure measurements (4 Dec)

| What | Result |
|---|---|
| 8B short answer (12 prompts) | p50 0.26 s, p95 0.36 s |
| 8B A/B gate (`max_tokens=1`, logprobs) | p50 0.12 s, p95 0.14 s |
| 70B, 60 tokens (12 prompts) | p50 2.75 s, p95 3.5 s |
| 70B × 12 parallel | 2.44 s wall, 0 errors |
| 70B-thinking (≈470 tokens) | ≈ 8 s; reasoning inside `<\|inner_prefix\|>…<\|inner_suffix\|>` in the content |
| 8B-thinking | ≈ 1.3 s; reasoning in a separate `reasoning` field |
| `logprobs` / `top_logprobs` | supported on 8B and 70B; distributions very peaked, so calibration is needed |
| Image input (`image_url` data URI) | accepted by the gateway |
| 70B decode speed | **≈10 tok/s** (400 tokens = 39 s). A 900-token JSON answer timed out at 25 s → 70B must not write long outputs |
| 8B decode speed | ≈160 tok/s (400 tokens = 2.4 s) |
| Decision | **8B writes the claims, 70B judges them** (1-token logprob checks, prefill only, parallel). Cross-model check: the writer never verifies itself |
| Finding | Without documents, 8B gave a confidently wrong definition of a basic product term. Grounding and gates are required. |

## Runs

| Date | Tag | Commit | Sets | Score | FP | Answer ok | Refusal ok | Clarify ok | Citation acc. | p50 / p95 s | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 12-04 | c6-vague | ad16d4d | 231, G3 + vague-question clarify, build-up/CL regex fixes, plate rows, language markers | **+17.0** | 28 | 29 (+6 partial) | 82 | 12 | 0.89 / 0.76 | 1.24 / 4.71 | Best so far. Vague questions now ask back (correct clarifications 6 → 12); FR still weakest (−6.5, 7 FP) |
| 12-04 | c5-g3-dense | e326744 | 231, G3 v2 router, bge-m3 dense ON | −33.0 | 43 | | | | 0.85 / 0.69 | 1.32 / 3.60 | Dense retrieval adds loosely related pages; writer uses them → more FP. Cut unless re-weighted |
| 12-04 | c5-g3 | e326744 | 231, G3 v2 router, dense off | −8.0 | 33 | 26 (+7 partial) | 81 | 6 | 0.84 / 0.71 | 1.07 / 4.05 | Fewer needless refusals (40 vs 50) but more FP: G3 lets more questions reach the answer paths. Both C5 runs ran concurrently |
| 12-04 | c4-all | 946368d | train+extra+synth (231), judge v2, no dense | +8.0 | 27 | 26 (+7 partial) | 84 | 4 | 0.87 / 0.73 | 0.93 / 3.15 | First run on the full set: n-suffix fix, neighbouring lengths for traps, SQL selection + hardboard paths. FP analysis pending |
| 12-04 | c0-no-tables | uncommitted | train+extra (20), no lang hint, judge on | −4.5 | **2** | 1/11 | 5/5 | 1/1 | 3/3 doc+page | 1.53 / 3.26 | No fact tables yet → codes unresolved → 11 needless refusals. FP 1: the 8B writer distorted a paraphrase ("magnets" → "magnetic heaters"); the lenient support check let it through (p=0.99). FP 2: incomplete answer at High confidence. → strict element-wise support prompt (v2) |

## Gate prompt probe (4 Dec, 20 practice questions, 8B A/B logprob)
| Prompt | Technical in-scope questions with p(in) ≥ 0.5 | Out-of-scope (price, wind load, third-party) p(in) |
|---|---|---|
| v1 "strict intake classifier" | 8 of 14 (several at 0.00–0.27) | 0.00 |
| v2 + "decide only the topic, not whether the answer is known" | 14 of 14 at ≥ 0.88 except the article-number lookup (0.00) | 0.00 |
| v3 = v2 with letters swapped | worse (position bias) | 0.00 |

Shipped: v2 plus an explicit "article/material number lookup" in scope. Logprob gates are very sensitive to the prompt wording. Each wording change needs a measured run.

## G3 v2: probe swarm vs multiple-choice router (4 Dec, 33 labelled practice-style questions, not test_5)
Idea (team): instead of one scope yes/no, ask several small questions about the kind of question.

| Variant | Result | p50 |
|---|---|---|
| 8B yes/no probes ("is this commercial / a calculation / third-party?"), 4 prompt formats | **chance level on positives**: the 8B answers "no" almost always, in every format; only the scope probe works (9/10) | 0.1 s |
| 8B one multiple-choice question (5 categories), zero-shot / few-shot | 27/33 / 28/33 | 0.10–0.14 s |
| **70B one multiple-choice question, zero-shot** | **32/33** | **0.17 s** |

Finding: with 1 output token (prefill only), the 70B is as fast as the 8B. The swarm idea survives as a parallel
**permutation ensemble** (same multiple-choice question, letters reversed, averaged against position bias) plus a
parallel question-type classifier. Shipped as G3 v2 (`gates/probes.py`): refuses only at p ≥ 0.90; the G1
off-topic rule ("no domain word") now refuses only if G3 does not see a technical question.

### Gate eval, 231 questions (train + extra + synth; traps count as in scope, the SQL premise check handles them)
| Gate | In-scope wrongly rejected | Out-of-scope caught (of 55) | Reject F1 | mean ms |
|---|---|---|---|---|
| G1 rules only | 44 | 29 | 0.45 | 0 |
| Jan's gate (8B tool call) | 48 | 37 | 0.53 | 383 |
| A/B logprob 8B (prompt v2) | 18 | 41 | 0.72 | 116 |
| G3 v2 router on 8B | 1 | 12 | 0.35 | 123 |
| **G3 v2 router on 70B** | **0** | 33 | **0.75** | 299 |
| G3 v2 70B + G1 rules (hard/soft split) | **0** | 33 | **0.75** | 390* |

\* measured while a full eval ran on the gateway. Before the hard/soft split, the rules added 3 wrong rejections
("DT-4,8 in 200 mm lieferbar?", "can I still order it?", "bestellen möglich?" are existence questions). Now
ambiguous words (lieferbar, order, bestellen, stock) refuse only if G3 agrees; price/EAN/currency refuse directly.
Shipped: G1 (hard) → G3 70B router → G1 soft/off-topic only with G3 agreement. The 22 out-of-scope questions the
gate lets through still reach the grounded answer paths (mostly "not documented").

## Planned ablations (in order)
1. Template path vs RAG-only 70B.
2. Retrieval: entity filter / BM25 / with and without EN rewrite / bge-m3 dense / reranker (recall@5, doc+page hit).
3. Verification: number whitelist → + 8B support check → + 70B downgrade (FP vs needless refusals).
4. Gate: Jan's tool-call gate vs Kev-style logprob A/B gate (in/out-of-scope F1, abstention rate, latency).
5. Agentic path: Apertus-70B calling the SQL/search tools itself vs the fixed router.
6. Tier 2 (only after FP = 0 and p50 < 5 s): thinking pass, self-consistency N=3, 8B/70B agreement, hallucination probe, LoRA gate.
