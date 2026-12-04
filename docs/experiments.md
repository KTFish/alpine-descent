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
| 12-04 | c0-no-tables | uncommitted | train+extra (20), no lang hint, judge on | −4.5 | **2** | 1/11 | 5/5 | 1/1 | 3/3 doc+page | 1.53 / 3.26 | No fact tables yet → codes unresolved → 11 needless refusals. FP 1: the 8B writer distorted a paraphrase ("magnets" → "magnetic heaters"); the lenient support check let it through (p=0.99). FP 2: incomplete answer at High confidence. → strict element-wise support prompt (v2) |

## Gate prompt probe (4 Dec, 20 practice questions, 8B A/B logprob)
| Prompt | Technical in-scope questions with p(in) ≥ 0.5 | Out-of-scope (price, wind load, third-party) p(in) |
|---|---|---|
| v1 "strict intake classifier" | 8 of 14 (several at 0.00–0.27) | 0.00 |
| v2 + "decide only the topic, not whether the answer is known" | 14 of 14 at ≥ 0.88 except the article-number lookup (0.00) | 0.00 |
| v3 = v2 with letters swapped | worse (position bias) | 0.00 |

Shipped: v2 plus an explicit "article/material number lookup" in scope. Logprob gates are very sensitive to the prompt wording. Each wording change needs a measured run.

## Planned ablations (in order)
1. Template path vs RAG-only 70B.
2. Retrieval: entity filter / BM25 / with and without EN rewrite / bge-m3 dense / reranker (recall@5, doc+page hit).
3. Verification: number whitelist → + 8B support check → + 70B downgrade (FP vs needless refusals).
4. Gate: Jan's tool-call gate vs Kev-style logprob A/B gate (in/out-of-scope F1, abstention rate, latency).
5. Agentic path: Apertus-70B calling the SQL/search tools itself vs the fixed router.
6. Tier 2 (only after FP = 0 and p50 < 5 s): thinking pass, self-consistency N=3, 8B/70B agreement, hallucination probe, LoRA gate.
