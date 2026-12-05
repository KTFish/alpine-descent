# Kev-8B Filter Gate & Retrieval Evaluation Summary

## Models Used

| Role | Model | Setup |
|---|---|---|
| **Predicate Gate & Soft-Router** | `KtheFISH/alpinedescent-kev8b` (private HF repo) | Text-only `swiss-ai/Apertus-v1.5-8B` (`ApertusForCausalLM`, `vocab_size=131072`) fine-tuned via `jaredpalmer/kev@0588f85` + `apertus.patch` (`lora=16`, `41.9M` trainable params, `1` epoch, `bf16`, `193s` on RTX PRO 6000). |
| **Synthetic Data Teacher** | `apertus-v1-5-70b` | Keera gateway (`scripts/generate_kev_dataset.py`). |
| **Dense Retriever** | `microsoft/harrier-oss-v1-0.6b` | `bf16` on GPU (`web_search_query` prompt), compared against `BM25Okapi` (`src/rag.py`). |
| **RAG Writer & Baseline Gate** | `apertus-v1-5-8b` | Keera gateway (`src/rag.py`, `src/gate.py`). |

## Data Used

* **Kev Training / Calibration / Dev Splits (`data/kev/`, zero SFS document text, `test_5` excluded):**
  `1,094` synthetic 4-language records (`DE: 278`, `EN: 273`, `FR: 272`, `IT: 271`), grouped by scenario into `train` (`735`), `calib` (`168`), and `dev` (`191`), covering 1 Group A `choice` card (`gate_category`) and 15 Group B/C `noul` cards (each `>= 50` positives).
* **RAG & Gate Benchmarks:**
  * `resources/processed/benchmarks/product_questions.jsonl`: `34` mechanical SKU/material-number queries (`27` answerable `DE`/`EN` with `Product Sheets/*.pdf p.2` ground truth + `7` negative abstention queries).
  * `practice_set/SFS_training_set_10.jsonl`: `10` queries (`DE`/`EN`/`IT`) covering datasheets, web-shop, wind-load, out-of-portfolio, and `underspecified`.
  * `practice_set/SFS_extra_training_set_10.jsonl`: `10` general SFS queries.
  * `practice_set/SFS_test_set_5.jsonl`: locked holdout, excluded from all training and tuning.

## Evaluation Results

### 1. Kev-8B Gate Calibration & Accuracy (`dev.jsonl`, `191` queries / `2,036` questions)

* **`kev_sfs_v1` (1 epoch):** `87.5%` accuracy · `0.047` calibrated ECE (`T = 0.69` fitted on `calib.jsonl`) · `233.4 ms` median GPU latency (`239.9 ms` p95) · Early-gate (`1 - p_technical >= 0.90`): `0/123` false refusals, `3/68` out-of-scope caught.
* **`kev_sfs_v2` (3 epochs, uncalibrated `T = 1.0`):** **`95.7%` accuracy** (`0.9568`) · **`0.027` ECE** · `0.080` Brier · `gate_category` **`177/191` (`92.7%`)** · Early-gate (`1 - p_technical >= 0.90`): `5/123` false refusals, **`54/68` out-of-scope caught**.
* **By language (`kev_sfs_v1`):** `DE` `0.885` (`49` q) · `EN` `0.879` (`48` q) · `FR` `0.867` (`47` q) · `IT` `0.867` (`47` q).

### 2. End-to-End BM25 RAG (Default Heuristics Enabled, `top_k=5`)

| Dataset | `--gate none` | `--gate kev` (`v1`, `alpha=1.0`, `tau=0.5`) | `--gate kev` (`v2`, full corpus `19,495` chunks, `alpha=2.0`) | `--gate keera` |
|---|---:|---:|---:|---:|
| `product_questions.jsonl` (`34`) | `24/34` (`70.6%`) | `24/34` (`70.6%`) | **`25/34` (`73.5%`) · `Recall@5=27/27 (100.0%)` · `MRR=0.932`** | `23/34` (`67.6%`) |
| `SFS_training_set_10.jsonl` (`10`) | `9/10` (`90.0%`) | `9/10` (`90.0%`) | **`10/10` (`100.0%`)** | `9/10` (`90.0%`) |
| `SFS_extra_training_set_10.jsonl` (`10`) | — | — | **`10/10` (`100.0%`)** | — |

Kev avoided the hard-filtering recall loss seen on Keera (`PQ-021`, `PQ-023`) while running faster (`1.17s` vs. `1.35s` median).

### 3. Pure Retriever Ablation (`--no-heuristics`, `product_questions.jsonl` `27` answerable queries)

Disabling `src/rag.py`'s hardcoded `Product Sheets/` and 6–7 digit `exact_ids` ranking rules isolates Kev's soft-boost lift:

| Retriever | All (`27`) `Recall@5` / `MRR` | `DE` (`17`) `Recall@5` / `MRR` | `EN` (`10`) `Recall@5` / `MRR` |
|---|---|---|---|
| **Pure BM25** | `11/27` (`40.7%`) · `0.331` | `3/17` · `0.103` | `8/10` · `0.720` |
| **Pure BM25 + Kev (`alpha=1.0`)** | `11/27` (`40.7%`) · `0.333` | `3/17` · `0.103` | `8/10` · `0.725` |
| **Pure BM25 + Kev (`alpha=2.0`)** | **`12/27` (`44.4%`) · `0.370`** | **`4/17` · `0.162`** | `8/10` · `0.725` |
| **Pure Harrier-0.6B** | `9/27` (`33.3%`) · `0.267` | `3/17` · `0.147` | `6/10` · `0.470` |
| **Pure Harrier-0.6B + Kev (`alpha=0.5–2.0`)** | **`10/27` (`37.0%`) · `0.333`** | **`4/17` · `0.206`** | **`6/10` · `0.550`** |

On `SFS_extra_training_set_10.jsonl`, both Pure BM25 and Pure BM25 + Kev (`alpha=1.0`) scored `10/10` (`100.0%`).

### 4. Pre-Ingested SQLite Index (`index/sfs.sqlite`, `14,841` chunks, `--gate kev` `v2`, `alpha=2.0`, `top_k=5`)

Replacing the PyMuPDF sliding-window chunker in `src/rag.py` with `load_chunks_from_sqlite()` (`searchable = 1`, `is_latest = 1` from `sfs.sqlite`):

| Dataset | PyMuPDF (`19,495` chunks) | `index/sfs.sqlite` (`14,841` chunks) |
|---|---:|---:|
| `product_questions.jsonl` (`34`) | `25/34` (`73.5%`) · `Recall@5=27/27 (100.0%)` · `MRR=0.932` | **`30/34` (`88.2%`)** · `Recall@5=27/27 (100.0%)` · **`MRR=1.000`** |
| `SFS_extra_training_set_10.jsonl` (`10`) | `10/10` (`100.0%`) | **`10/10` (`100.0%`)** |
| `SFS_training_set_10.jsonl` (`10`) | `10/10` (`100.0%`) | `9/10` (`90.0%`) |

### 5. Revision 3 Unified Development Benchmark (`offline-evidence-rev3-r1`, `108` cases)

Evaluated `scripts/run_jacob_benchmark.py` (`kev_sfs_v2` on GPU + BM25 `top_k=5`, `alpha=2.0`, `tau=0.5` over `fields-final.sqlite`'s `46,170` passages, `apertus-v1-5-8b` generator) and scored offline with `score.py`:

| Metric | Value |
|---|---:|
| **Core answer accuracy** | **45 / 108 (41.7%)** |
| **Outcome accuracy** | **69 / 108 (63.9%)** |
| **Core assertion accuracy** | 107 / 198 (54.0%) |
| **Supporting assertion accuracy** | 12 / 51 (23.5%) |
| **Grounded core accuracy** | 15 / 108 (13.9%) |
| **Strict pass** | 11 / 108 (10.2%) |
| **Candidate recall (`BM25@5`)** | 45 / 111 (40.5%) |
| **Citation coverage / accuracy** | 33 / 111 (29.7%) · 44 / 127 (34.6%) |
| **Unsupported answer rate** | 58 / 108 (53.7%) |
| **Needless refusal rate** | 25 / 85 (29.4%) |
| **Clarification outcome accuracy** | 1 / 4 (25.0%) |
| **Latency (mean / p50 / p95)** | `1.34s` / `1.29s` / `2.32s` |

Grades: `full_correct`: `9` · `core_correct`: `6` · `partial`: `19` · `incorrect_or_unsupported`: `74`. Key bottlenecks: pure BM25 `top_k=5` misses ~60% of gold passages (`candidate_recall = 40.5%`), and page-level `[path p.page]` citations either omit passage IDs or attach multiple passages from the same page.

## Current Limitations & Next Steps

1. **Index full corpus in `src/rag.py`:** `DEFAULT_INCLUDE_DIRS` currently indexes only `("Catalogues", "Product Sheets")`, leaving `Warranties/`, `DoPs/`, `Hardboard recommendations/`, and `FR Infos/` unindexed.
2. **Train 2+ epochs:** Sharpen Group A confidence above `0.90` for out-of-scope early-exit recall.
3. **Hybrid retrieval:** Combine BM25 (strong on `EN` exact SKUs) + Harrier-0.6B (stronger on cross-lingual `DE` queries) with Kev soft-boost (`alpha >= 0.5` for dense, `alpha >= 2.0` for BM25).
