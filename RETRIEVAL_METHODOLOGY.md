# Retrieval Methodology — DejaVu Ops (Phase 2)

**Implementation:** [backend/app/services/adaptive_retrieval.py](backend/app/services/adaptive_retrieval.py)

---

## Pipeline Stages

1. **Hard Scope & Tag Filter:** Reject candidates whose normalized `(service, environment)` does not exactly match the query, or whose explicit `technology_tags` are disjoint.
2. **Tokenization & Signature Extraction:**
   - Remove stop words and scope names (`service`, `environment`) so identical service names cannot create spurious matches.
   - Extract normalized operational error signatures (`http_504`, `exit_code_137`, `oom_killed`, `connection_pool_exhausted`, `too_many_connections`, `max_surge`, `db_pool_size`, `sqlstate_40p01`, `dns_timeout`, `crashloopbackoff`, `imagepullbackoff`, `429`, `circuit_breaker`, etc.).
3. **IDF-Weighted Keyword Score (`[0, 1]`):** Compute IDF across the in-scope corpus so common words contribute less than discriminating terms.
4. **Error-Signature Overlap Score (`[0, 1]`):** Fraction of query error signatures matched in candidate text/signatures.
5. **Optional Compatible Semantic Score (`[0, 1]`):** Cosine similarity **only** when query and candidate share the same semantic `embedding_model` (`embedding_is_semantic=True`).
6. **Abstention Gate (Pre-Feedback!):**
   - Compute normalized `base_evidence` from keyword + error signature (+ semantic when available).
   - Reject any candidate below `min_evidence_score` (default `0.22`), or lacking any anchor (`>= 1` shared signature OR `>= 2` shared terms OR compatible semantic match).
   - Feedback, recency, and effectiveness **cannot** bypass this gate.
7. **Final Ranking Score:**
   $$\text{score} = \max\Big(0,\; \text{base\_evidence\_weighted} + w_{\text{eff}}\cdot\text{eff}_{\text{norm}} + w_{\text{rec}}\cdot\text{recency} + \text{clamp}(\text{feedback}, -0.25, +0.25)\Big)$$

### Signal Weights

| Mode | Keyword | Error Signature | Semantic | Effectiveness | Recency (90d half-life) | Feedback Bounds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Offline deterministic | `0.45` | `0.40` | `0.00` | `0.10` | `0.05` | `[-0.25, +0.25]` |
| Compatible semantic | `0.25` | `0.30` | `0.30` | `0.10` | `0.05` | `[-0.25, +0.25]` |

## Evidence-Backed Output (No Fake Confidence %)

Every `EvidenceRecommendation` returns raw `score_breakdown`, `supporting_incidents`, `retrieval_reasons`, `similarities`, `differences`, `evidence_availability`, `uncertainty_notes`, `verification_steps`, `advisory_only: true`, and `requires_human_approval: true`. It intentionally omits fabricated "87% confidence" percentages.

## Known Limitations

- Offline deterministic mode does **not** capture synonyms or paraphrases without overlapping terms/signatures (e.g., `"connection dropped"` vs `"ECONNRESET"`).
- Error signature regexes cover common SRE/K8s/Postgres failure patterns and require curation for new stacks.
- Effectiveness score treats all recorded remediation actions equally per incident (no severity weighting).
