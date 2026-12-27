# Retrieval Evaluation v2 Report — 52-Query A/B/C/D Ablation

**Date:** 2026-12-27  
**Dataset:** [evals/dataset_heldout_v2.json](evals/dataset_heldout_v2.json) (`52` queries, `22` corpus records, synthetic)  
**Runner:** [evals/run_eval_v2.py](evals/run_eval_v2.py)  
**Outputs:** [evals/results/eval_results_v2.json](evals/results/eval_results_v2.json) · [evals/results/eval_results_v2.csv](evals/results/eval_results_v2.csv)  
**Historical v1 preservation:** All 5 v1 files verified **byte-for-byte unchanged** via SHA-256.

> **Disclaimer:** Synthetic evaluation measures scope isolation, ranking ablations, abstention, and feedback resilience. It does **not** establish real-world production accuracy.

---

## Metric Definitions & Denominators

- **Query denominator:** `N = 52` total queries (`15` abstention queries where `expected_relevant = []`; `37` in-scope retrieval queries).
- **Precision@1 (`P@1`):** `1.0` if rank-1 is in `expected_relevant` (or `abstained` when `expect_abstention=true`), else `0.0`, averaged over `N = 52`.
- **Precision@3 (`P@3`):** `|retrieved[:3] ∩ expected| / len(retrieved[:3])` (or `1.0` if abstained correctly), averaged over `N = 52`.
- **Recall@3 (`R@3`):** `|retrieved[:3] ∩ expected| / |expected|` (or `1.0` if abstained correctly), averaged over `N = 52`.
- **MRR:** Mean reciprocal rank of the first relevant result in top-3 (`1.0` for correct abstention), averaged over `N = 52`.
- **Cross-env / Cross-service leakage:** Total count of returned items whose `environment` or `service` differs from the query.
- **Abstention accuracy:** Fraction of the `15` abstention queries where the retriever returned `[]`.

---

## A/B/C/D Ablation Results

| Mode | P@1 | P@3 | R@3 | MRR | Env Leaks | Svc Leaks | Abstain (`15`) | p95 Latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **A. Unscoped keyword** | `0.750` | `0.385` | `0.779` | `0.779` | `23` | `55` | `0.333` | `0.379 ms` |
| **B. Scoped keyword** | `0.923` | `0.881` | `0.933` | `0.933` | **`0`** | **`0`** | `0.933` | `0.057 ms` |
| **C. Scoped adaptive (no feedback)** | **`0.981`** | **`0.897`** | **`1.000`** | **`0.990`** | **`0`** | **`0`** | **`1.000`** | `0.946 ms` |
| **D. Scoped adaptive + feedback** *(incl. 5× adversarial spam)* | **`0.981`** | **`0.897`** | **`1.000`** | **`0.990`** | **`0`** | **`0`** | **`1.000`** | `0.817 ms` |

### What Each Ablation Proves

- **A → B (Scope gate alone):** Eliminated all **`23`** cross-environment and **`55`** cross-service leaks, lifting `P@3` by **`+0.496`** and abstention from `0.333 → 0.933`.
- **B → C (Adaptive ranking + signatures + abstention):** Lifted `P@1` by **`+0.058`**, `R@3` to **`1.000`**, `MRR` to **`0.990`**, and abstention to **`1.000`** (`15/15`).
- **C → D (Feedback resilience under attack):** 5 duplicate adversarial `useful + succeeded` votes from `attacker` targeting failed hypothesis `v2-chk-pool-conflict` were collapsed to 1 vote and countered by honest team feedback + bounded `[-0.25, +0.25]` clamp — **zero degradation** across every metric.

---

## Honest Failure Analysis

- **Mode D `P@1` failure (`1 / 52`):**
  - `q06` (`similar_symptom_diff_cause`): query `"orders table sequential scan latency causing HTTP 504"` expected `v2-chk-seqscan` at rank 1, but returned `["v2-chk-pool-new", "v2-chk-seqscan", "v2-chk-pool-dup"]` (`R@3 = 1.0`, `RR = 0.5`).
  - **Cause:** `v2-chk-pool-new` shares `http_504`, is more recent, and had honest `useful` feedback (`+0.20`), edging out `v2-chk-seqscan`'s extra plain-token matches (`orders`, `sequential`, `scan`).
  - **Action:** Recorded honestly without tuning weights on the held-out v2 dataset. A future improvement should distinguish generic HTTP status signatures (`http_504`) from specific root-cause tokens (e.g., query-adaptive signature weighting or semantic embeddings).

## Limitations

- Synthetic dataset with curated vocabulary; does not test noisy real-world stack traces, typos, or live semantic embeddings.
- Offline mode cannot evaluate paraphrase recall without an external embedding provider.
