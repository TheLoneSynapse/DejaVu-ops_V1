# Retrieval Benchmark Report — DejaVu Ops (Phase 2)

**Date:** 2026-12-27  
**Runner:** [evals/run_eval.py](evals/run_eval.py)  
**Datasets:** [evals/dataset_dev.json](evals/dataset_dev.json) (dev split) · [evals/dataset_heldout.json](evals/dataset_heldout.json) (independent held-out split)  
**Reproducible Outputs:** [evals/results/eval_results.json](evals/results/eval_results.json) · [evals/results/eval_results.csv](evals/results/eval_results.csv)  
**Mode:** 100% offline deterministic (zero external inference, zero paid APIs).

---

## Measured Results

### Development Split (`8` queries, corpus=`8`)

| Metric | Baseline (Unscoped Keyword) | Phase 2 Adaptive (Offline) | Delta |
| --- | ---: | ---: | ---: |
| Precision@1 | `1.000` | `1.000` | `0.000` |
| Precision@3 | `0.521` | **`0.854`** | **`+0.333`** |
| Recall@3 | `1.000` | `1.000` | `0.000` |
| MRR | `1.000` | `1.000` | `0.000` |
| Cross-env leakage count | `3` | **`0`** | **`-3`** |
| Cross-service leakage count | `4` | **`0`** | **`-4`** |
| Abstention accuracy | `1.000` (1/1) | `1.000` (1/1) | `0.000` |
| p95 latency (ms) | — | **`1.938 ms`** | — |

### Held-Out Split (`10` queries, corpus=`8` — *not tuned against*)

| Metric | Baseline (Unscoped Keyword) | Phase 2 Adaptive (Offline) | Delta |
| --- | ---: | ---: | ---: |
| Precision@1 | `0.900` | **`1.000`** | **`+0.100`** |
| Precision@3 | `0.450` | **`0.950`** | **`+0.500`** |
| Recall@3 | `0.900` | **`1.000`** | **`+0.100`** |
| MRR | `0.900` | **`1.000`** | **`+0.100`** |
| Cross-env leakage count | `5` | **`0`** | **`-5`** |
| Cross-service leakage count | `12` | **`0`** | **`-12`** |
| Abstention accuracy | `0.500` (1/2) | **`1.000` (2/2)** | **`+0.500`** |
| p95 latency (ms) | — | **`0.697 ms`** | — |

### Controlled Feedback Rank-Shift Verification (`dev`)

| Stage | Ranked Incident IDs | Verified |
| --- | --- | --- |
| Before feedback | `["dev-inc-01", "dev-inc-08", "dev-inc-02"]` | Baseline |
| After `dev-inc-01` (`irrelevant`+`failed`) & `dev-inc-08` (`useful`+`succeeded`) | `["dev-inc-08", "dev-inc-01", "dev-inc-02"]` | `ranking_shifted: true` |
| After reverting both feedback entries | `["dev-inc-01", "dev-inc-08", "dev-inc-02"]` | `revert_restored_exact_order: true` |

---

## Honest Limitations & Failure Analysis

1. **Small synthetic corpus:** Both splits contain 8 corpus records and 8–10 curated queries. Treat these numbers as **regression baselines verifying scoping, signature matching, abstention, and feedback ordering** — **not** as statistically significant production accuracy claims.
2. **No semantic embedding benchmark:** Because no external inference calls were allowed, semantic embeddings (`google-genai`) were not benchmarked. Real-world paraphrases without shared tokens/signatures will score lower in offline mode.
3. **Why P@3 < 1.000 on `dev` (`0.854`):** On `checkout-api/prod`, `dev-inc-01`, `dev-inc-02`, and `dev-inc-08` legitimately share `http_504` / `connection_pool_exhausted` terms, so the adaptive ranker surfaces related context in ranks 2–3 while keeping the exact match at rank 1 (`P@1 = 1.000`).
4. **Why baseline failed held-out `ho-q9-cross-service-miss`:** Without a scope gate, the baseline returned `orders-api` and `payments-api` records for `search-api/prod` (12 cross-service leaks, 5 cross-env leaks).

## How to Reproduce

```bash
backend/.venv/bin/python evals/run_eval.py
```
