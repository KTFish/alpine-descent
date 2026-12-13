# Benchmark results, 5 Dec 2026 (metrics only)

Raw numbers behind [../cross-pipeline-results.md](../cross-pipeline-results.md). Every file here holds counts, rates and
latencies only: no SFS text, no questions, no answers, no labels. The per-question outputs (which contain SFS text)
stay outside git in `../data/derived/engines/runs/` and `../data/derived/runs/xeng_*`.

| Folder / file | What |
|---|---|
| `dev108/<engine>_<run>.json` | the 108-case development benchmark, output of the kit's `score.py` (kit `team-benchmark-rev3-repaired-r1`) |
| `retrieval.md` | retrieval-only comparison: gold page in the top k, per retriever, on the benchmark's gold (87) and the hybrid pipeline's gold (15) |
| below | our 231 eval (practice train 10 + extra 10 + synthetic 211, 70B judge) and the 34 product questions |

Engine names: `alpine` = ours (`finalA` before the constraint fixes, `finalB`/`finalB2` = the final pipeline, `finalC` =
final + the hybrid retriever list), `hybrid70b` / `hybrid8b` = the hybrid RAG pipeline with the 70B / 8B writer, `kev_bm25` /
`kev_bm25_fields` = Kev gate + BM25 on the hybrid index / the benchmark DB, `clef` = Clef + hybrid retry,
`std8b` = Standard 8B baseline, `kitv0_kit` = the older typed-facts kit pipeline.

Notes:
- `dev108/alpine_2026…102616` and `alpine_routes_…` were scored with the first adapter rule; `alpine_final*` with the
  corrected rule (a sourced "not documented" answer counts as `insufficient_evidence`). See section 7 of the results doc.
- Remote engines cite pages of their own index, mapped to one passage of the benchmark DB: grounded / strict are lower
  bounds for them (`scripts/bench_dev108.py`).
- Latencies were measured with several runs sharing the Apertus gateway.

## Our 231 eval

Points: false positive −3, correct +1, needless refusal / ask-back −0.5.

### alpine
```
score 153.0 (0.662/item)  FP=6  uncertain=0  must-have 306/570
refusal P/R=0.806/0.956  abstain=0.61  clarify P=0.636  cite doc/page=0.911/0.722 (n=90)  faithfulness=0.961
latency p50=0.326s p95=1.746s max=3.518s  sla={'<2s': 221, '2-5s': 10}
outcomes: {'correct_answer': 62, 'correct_refusal': 86, 'correct_clarify': 25, 'partial_answer': 19, 'needless_refusal': 17, 'false_positive': 6, 'needless_clarify': 9, 'refusal_instead_of_clarify': 4, 'clarify_instead_of_refusal': 3}
```
### finalA
```
score 153.0 (0.662/item)  FP=6  uncertain=0  must-have 306/570
refusal P/R=0.806/0.956  abstain=0.61  clarify P=0.636  cite doc/page=0.911/0.722 (n=90)  faithfulness=0.961
latency p50=0.326s p95=1.365s max=3.489s  sla={'<2s': 226, '2-5s': 5}
outcomes: {'correct_answer': 62, 'correct_refusal': 86, 'correct_clarify': 25, 'partial_answer': 19, 'needless_refusal': 17, 'false_positive': 6, 'needless_clarify': 9, 'refusal_instead_of_clarify': 4, 'clarify_instead_of_refusal': 3}
```
### finalB
```
score 153.0 (0.662/item)  FP=6  uncertain=0  must-have 314/570
refusal P/R=0.806/0.956  abstain=0.61  clarify P=0.636  cite doc/page=0.911/0.722 (n=90)  faithfulness=0.962
latency p50=0.33s p95=1.467s max=3.523s  sla={'<2s': 226, '2-5s': 5}
outcomes: {'correct_answer': 62, 'correct_refusal': 86, 'correct_clarify': 25, 'partial_answer': 19, 'needless_refusal': 17, 'false_positive': 6, 'needless_clarify': 9, 'refusal_instead_of_clarify': 4, 'clarify_instead_of_refusal': 3}
```
### finalB2
```
score 154.5 (0.669/item)  FP=6  uncertain=0  must-have 315/570
refusal P/R=0.813/0.956  abstain=0.606  clarify P=0.636  cite doc/page=0.912/0.725 (n=91)  faithfulness=0.962
latency p50=0.358s p95=1.57s max=3.264s  sla={'<2s': 223, '2-5s': 8}
outcomes: {'correct_answer': 63, 'correct_refusal': 86, 'correct_clarify': 25, 'partial_answer': 19, 'needless_refusal': 16, 'false_positive': 6, 'needless_clarify': 9, 'refusal_instead_of_clarify': 4, 'clarify_instead_of_refusal': 3}
```
### finalC
```
score 147.0 (0.636/item)  FP=9  uncertain=0  must-have 318/570
refusal P/R=0.835/0.945  abstain=0.589  clarify P=0.636  cite doc/page=0.916/0.726 (n=95)  faithfulness=0.962
latency p50=0.335s p95=2.204s max=3.881s  sla={'<2s': 213, '2-5s': 18}
outcomes: {'correct_answer': 64, 'correct_refusal': 85, 'correct_clarify': 25, 'partial_answer': 19, 'needless_refusal': 13, 'false_positive': 9, 'needless_clarify': 9, 'refusal_instead_of_clarify': 4, 'clarify_instead_of_refusal': 3}
```
### hybrid70b
```
score -77.0 (-0.333/item)  FP=64  uncertain=0  must-have 195/568
refusal P/R=0.72/0.736  abstain=0.498  clarify P=0.773  cite doc/page=0.696/0.5 (n=112)  faithfulness=0.5
latency p50=5.434s p95=17.944s max=32.256s  sla={'5-10s': 53, '2-5s': 48, '<2s': 64, '>10s': 66}
outcomes: {'partial_answer': 13, 'correct_answer': 33, 'needless_refusal': 24, 'correct_refusal': 73, 'correct_clarify': 17, 'false_positive': 64, 'needless_clarify': 5, 'refusal_instead_of_clarify': 2}
```
### hybrid8b
```
score -54.5 (-0.236/item)  FP=58  uncertain=0  must-have 171/568
refusal P/R=0.722/0.769  abstain=0.515  clarify P=0.773  cite doc/page=0.778/0.546 (n=108)  faithfulness=None
latency p50=1.443s p95=3.192s max=7.998s  sla={'2-5s': 46, '<2s': 179, '5-10s': 6}
outcomes: {'partial_answer': 15, 'false_positive': 58, 'correct_answer': 31, 'needless_refusal': 23, 'correct_refusal': 78, 'correct_clarify': 17, 'needless_clarify': 5, 'refusal_instead_of_clarify': 4}
```
### clef
```
score -131.5 (-0.569/item)  FP=75  uncertain=0  must-have 135/568
refusal P/R=0.627/0.758  abstain=0.476  clarify P=None  cite doc/page=0.602/0.373 (n=118)  faithfulness=1.0
latency p50=1.014s p95=1.659s max=4.844s  sla={'<2s': 226, '2-5s': 5}
outcomes: {'partial_answer': 11, 'needless_refusal': 32, 'false_positive': 75, 'correct_answer': 31, 'correct_refusal': 73, 'refusal_instead_of_clarify': 9}
```
### std8b
```
score -156.5 (-0.677/item)  FP=77  uncertain=0  must-have 126/569
refusal P/R=0.543/0.692  abstain=0.502  clarify P=None  cite doc/page=0.587/0.367 (n=109)  faithfulness=1.0
latency p50=0.649s p95=1.187s max=4.173s  sla={'<2s': 230, '2-5s': 1}
outcomes: {'partial_answer': 9, 'needless_refusal': 42, 'false_positive': 77, 'incomplete_answer': 1, 'correct_refusal': 67, 'correct_answer': 24, 'refusal_instead_of_clarify': 11}
```
### kev_bm25
```
score -213.5 (-0.924/item)  FP=95  uncertain=0  must-have 160/569
refusal P/R=0.514/0.615  abstain=0.472  clarify P=None  cite doc/page=0.378/0.27 (n=111)  faithfulness=0.708
latency p50=1.951s p95=3.325s max=6.765s  sla={'<2s': 124, '2-5s': 104, '5-10s': 3}
outcomes: {'partial_answer': 7, 'needless_refusal': 36, 'correct_refusal': 71, 'false_positive': 95, 'correct_answer': 15, 'refusal_instead_of_clarify': 7}
```
### kitv0_kit
```
score 41.5 (0.18/item)  FP=0  uncertain=0  must-have 60/568
refusal P/R=0.411/0.967  abstain=0.983  clarify P=0.154  cite doc/page=1.0/1.0 (n=4)  faithfulness=1.0
latency p50=0.244s p95=0.426s max=2.254s  sla={'<2s': 230, '2-5s': 1}
outcomes: {'correct_answer': 3, 'needless_refusal': 98, 'correct_refusal': 89, 'correct_clarify': 2, 'refusal_instead_of_clarify': 28, 'needless_clarify': 9, 'clarify_instead_of_refusal': 2}
```

## the 34 product questions

`correct` needs material number and pack unit; `partial` = right material number without the pack unit.

| Run | Result |
|---|---|
| alpine | `{'correct': 27, 'correct_refusal': 7} cited 30/34 p50 0.22s p95 0.31s` |
| finalA.products | `{'correct': 27, 'correct_refusal': 7} cited 30/34 p50 0.24s p95 0.42s` |
| finalB.products | `{'correct': 27, 'correct_refusal': 7} cited 30/34 p50 0.24s p95 0.33s` |
| finalB2.products | `{'correct': 27, 'correct_refusal': 7} cited 30/34 p50 0.42s p95 1.21s` |
| finalC.products | `{'correct': 27, 'correct_refusal': 7} cited 30/34 p50 0.25s p95 0.46s` |
| hybrid70b | `{'partial': 19, 'correct': 8, 'correct_refusal': 6, 'false_positive': 1} cited 29/34 p50 4.93s p95 11.44s` |
| hybrid8b | `{'partial': 24, 'correct': 2, 'correct_refusal': 6, 'false_positive': 2} cited 27/34 p50 1.75s p95 2.09s` |
| clef | `{'partial': 10, 'correct': 5, 'needless_refusal': 3, 'false_positive': 12, 'correct_refusal': 4} cited 26/34 p50 0.91s p95 1.36s` |
| std8b | `{'partial': 9, 'correct': 4, 'needless_refusal': 10, 'false_positive': 8, 'correct_refusal': 3} cited 21/34 p50 0.70s p95 1.71s` |
| kev_bm25 | `{'partial': 21, 'correct': 5, 'needless_refusal': 1, 'correct_refusal': 6, 'false_positive': 1} cited 22/34 p50 1.74s p95 1.92s` |
| kitv0_kit | `{'correct': 8, 'needless_refusal': 19, 'correct_refusal': 7} cited 8/34 p50 0.23s p95 0.34s` |

## How these were produced

```bash
bash scripts/engine_services.sh                                   # the other engines as local services
uv run python -m scripts.bench_dev108 --engine <name>               # the 108-case benchmark
uv run python -m scripts.bench_products --engine <name> --out <f>  # 34 products
uv run python -m src.sfs_assistant.eval.run --engine <name> --sets train,extra,synth --judge --tag <tag>   # 231
bash scripts/xeng_analysis/final_ab.sh A|B|C                       # the paired final runs (paths are local)
```
`scripts/xeng_analysis/`: wrong-fact counts, the split by question origin, offline router simulations, the
abstention check for false positives. They read the per-question outputs outside git.

### finalD
```
score 154.0 (0.667/item)  FP=7  uncertain=0  must-have 323/570
refusal P/R=0.827/0.945  abstain=0.593  clarify P=0.636  cite doc/page=0.915/0.745 (n=94)  faithfulness=0.96
latency p50=0.358s p95=2.195s max=3.261s  sla={'<2s': 212, '2-5s': 19}
outcomes: {'correct_answer': 65, 'correct_refusal': 86, 'correct_clarify': 25, 'partial_answer': 18, 'needless_refusal': 14, 'false_positive': 7, 'needless_clarify': 9, 'refusal_instead_of_clarify': 4, 'clarify_instead_of_refusal': 3}
```

### finalW10
```
score 149.0 (0.645/item)  FP=8  uncertain=0  must-have 319/570
refusal P/R=0.827/0.945  abstain=0.593  clarify P=0.636  cite doc/page=0.904/0.723 (n=94)  faithfulness=0.96
latency p50=0.28s p95=2.188s max=3.488s  sla={'<2s': 216, '2-5s': 15}
outcomes: {'correct_answer': 63, 'correct_refusal': 86, 'correct_clarify': 25, 'partial_answer': 19, 'needless_refusal': 15, 'false_positive': 8, 'needless_clarify': 9, 'refusal_instead_of_clarify': 3, 'clarify_instead_of_refusal': 3}
```

### finalW05
```
score 144.0 (0.623/item)  FP=8  uncertain=0  must-have 312/570
refusal P/R=0.796/0.945  abstain=0.61  clarify P=0.636  cite doc/page=0.921/0.73 (n=89)  faithfulness=0.959
latency p50=0.278s p95=2.226s max=3.569s  sla={'<2s': 217, '2-5s': 14}
outcomes: {'correct_answer': 61, 'correct_refusal': 85, 'correct_clarify': 25, 'partial_answer': 18, 'needless_refusal': 18, 'false_positive': 8, 'needless_clarify': 9, 'refusal_instead_of_clarify': 4, 'clarify_instead_of_refusal': 3}
```
| finalD | `{'correct': 27, 'correct_refusal': 7} cited 30/34 p50 0.25s p95 0.50s` |
