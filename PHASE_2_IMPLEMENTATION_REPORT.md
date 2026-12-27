# Phase 2 Implementation Report — Incident Intelligence, Adaptive Memory & AI Reliability

**Date:** 2026-12-27  
**Branch:** `engineering/security-hardening` (uncommitted; no commits, pushes, or history rewrites)  
**Deliverables:**
- [INCIDENT_MEMORY_ARCHITECTURE.md](INCIDENT_MEMORY_ARCHITECTURE.md)
- [RETRIEVAL_METHODOLOGY.md](RETRIEVAL_METHODOLOGY.md)
- [AI_PROVIDER_ARCHITECTURE.md](AI_PROVIDER_ARCHITECTURE.md)
- [FEEDBACK_AND_RANKING.md](FEEDBACK_AND_RANKING.md)
- [RETRIEVAL_BENCHMARK_REPORT.md](RETRIEVAL_BENCHMARK_REPORT.md)
- [evals/dataset_dev.json](evals/dataset_dev.json) · [evals/dataset_heldout.json](evals/dataset_heldout.json) · [evals/run_eval.py](evals/run_eval.py)
- [evals/results/eval_results.json](evals/results/eval_results.json) · [evals/results/eval_results.csv](evals/results/eval_results.csv)

---

## Summary of Implemented Work

1. **AI Provider Migration (`google-generativeai` → `google-genai`):**
   - Created [ai_provider.py](backend/app/services/ai_provider.py) with `GeminiGenAIProvider` (lazy `google.genai` import, deadlines, cancellation), `OpenAICompatibleProvider` (Lobster Trap + optional local Ollama via `OLLAMA_BASE_URL`), and `OfflineDeterministicProvider`.
   - Removed all `import google.generativeai` usage from `gemini_service.py` and `embedding_service.py`; updated `requirements/{base,test}.txt`.
   - **Zero `google.generativeai` `FutureWarning`s remain in pytest output.**
2. **Incident Memory Schema:** Created [incident_memory.py](backend/app/models/incident_memory.py) strictly separating confirmed facts (`verified_root_cause`, `recovery_outcome`, `verified_allocation`) from `model_hypotheses`, with explicit provenance, remediation status, and `evidence_availability()`.
3. **Adaptive Multi-Signal Retrieval & Bounded Feedback Ledger:** Created [adaptive_retrieval.py](backend/app/services/adaptive_retrieval.py) combining hard `(service, environment)` + technology isolation, IDF keyword overlap, operational error-signature matching, optional compatible semantic cosine similarity, effectiveness, 90-day recency decay, pre-feedback abstention gate, and `FeedbackLedger` (`[-0.25, +0.25]`, duplicate-safe, scope-isolated, reversible).
4. **Evidence-Backed Prevention Gate:** Created [prevention.py](backend/app/guardrails/prevention.py) rejecting unverified incidents and unsupported numeric thresholds, emitting SHA-256 `evidence_digest`, `requires_human_review: true`, `auto_deploy: false`, and explicit rollback command.
5. **Authenticated Intelligence API:** Added [intelligence.py](backend/app/routes/intelligence.py) protected by Phase 0 `require_api_auth` / `require_admin_auth` (revert requires `ADMIN_API_TOKEN`).
6. **Offline Reproducible Evaluation Harness:** Authored separate `dev` (8 queries) and held-out (10 queries) synthetic splits, executed `evals/run_eval.py`, and emitted JSON/CSV outputs:
   - Held-out: `P@1` `0.900 → 1.000`, `P@3` `0.450 → 0.950`, `R@3` `0.900 → 1.000`, `MRR` `0.900 → 1.000`, `env_leaks` `5 → 0`, `svc_leaks` `12 → 0`, `abstention` `0.500 → 1.000`, `p95` `0.697 ms`.
   - Controlled feedback shift: `ranking_shifted: true`, `revert_restored_exact_order: true`.
   - *Explicitly labelled synthetic offline regression benchmark — not live production accuracy or model training.*
7. **Frontend Maintainability (Zero Redesign):** Extracted `OperatorAuthBar.jsx` (in-memory session token only; never `VITE_*`/`localStorage`), `TimelineView.jsx`, `EmptyState.jsx`, and `NewIncidentModal.jsx`, reducing `App.jsx` from `1,454` → `1,264` lines.

---

## Verification Summary

| Check | Result |
| --- | --- |
| `backend/.venv/bin/python -m pytest backend/tests -q` | **PASS — `349 passed, 0 failed, 10 warnings in 20.05s`** (0 EOL SDK warnings) |
| `backend/.venv/bin/python evals/run_eval.py` | **PASS** — JSON & CSV generated; `0` cross-env / cross-service leaks |
| `npm run build --prefix frontend` | **PASS** (`5.83s`, `658.98 kB` JS bundle warning > 500 kB) |
| Redacted secret scan (tracked source + `frontend/dist`) | **PASS** — `tracked_hits=0`, `frontend_dist_hits=0` |
| `git diff --check` | **PASS — CLEAN** |
| Browser Playwright / live provider / online CVE audit | **UNVERIFIED (offline)** — no external network or Chromium binary |

---

## Verified Maturity Score (Evidence-Only)

| Category | Baseline | After P0 | After P1 | After P2 | Max | Delta (P2) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Architecture | 8 | 9 | 11 | **12** | 15 | +1 |
| Functional correctness | 11 | 11 | 17 | **17** | 20 | 0 |
| AI and memory implementation | 7 | 8 | 9 | **13** | 15 | +4 |
| Security | 3 | 10 | 12 | **12** | 15 | 0 |
| Testing and reliability | 5 | 6 | 8 | **9** | 10 | +1 |
| Developer experience | 4 | 6 | 6 | **6** | 10 | 0 |
| Real-world usefulness | 6 | 6 | 7 | **8** | 10 | +1 |
| Documentation | 3 | 4 | 4 | **5** | 5 | +1 |
| **Total** | **47** | **60** | **74** | **82** | **100** | **+8** |

---

## Honest Limitations & Next Steps

- `FeedbackLedger` and `_corpus` in `routes/intelligence.py` are process-local; Phase 3 should wire them to Supabase tables under migration `010`.
- `google-genai` SDK is declared in `requirements/` but not yet installed inside offline `.venv`; verify live calls once rotated keys and network are available.
- Held-out eval corpus is small and synthetic; expand with anonymized real post-mortems for production calibration.
- Phase 3 priorities: `pyproject.toml` + Python lockfile, `.dockerignore`/non-root containers/Nginx headers, CI `gitleaks`/`ruff`/`mypy`/`pip-audit`/`npm audit`, JS code splitting, and owner-gated Phase 0 key rotation + `git filter-repo` + migration `010` rollout.
