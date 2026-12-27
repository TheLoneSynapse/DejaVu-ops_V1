# Phase 3 Implementation Report — Engineering Reliability, Durable Memory & Deployment Security

**Date:** 2026-12-27  
**Branch:** `engineering/security-hardening` (uncommitted; no commits, pushes, or history rewrites)  
**Deliverables:**
- [MEMORY_PERSISTENCE_REPORT.md](MEMORY_PERSISTENCE_REPORT.md)
- [RETRIEVAL_EVALUATION_V2.md](RETRIEVAL_EVALUATION_V2.md)
- [REPRODUCIBILITY.md](REPRODUCIBILITY.md)
- [DEPLOYMENT_SECURITY.md](DEPLOYMENT_SECURITY.md)
- [CI_VERIFICATION.md](CI_VERIFICATION.md)
- [evals/dataset_heldout_v2.json](evals/dataset_heldout_v2.json) · [evals/run_eval_v2.py](evals/run_eval_v2.py) · [evals/results/eval_results_v2.json](evals/results/eval_results_v2.json) · [evals/results/eval_results_v2.csv](evals/results/eval_results_v2.csv)

---

## Summary of Implemented Work

1. **Durable Feedback & Local Memory Persistence:** Upgraded `FeedbackLedger` ([adaptive_retrieval.py](backend/app/services/adaptive_retrieval.py)) with thread lock (`RLock`), cross-process advisory lock (`fcntl.flock`), atomic write (`mkstemp` + `fsync` + `os.replace`), fail-loud corruption handling, and write-failure rollback. Wired `DEJAVU_FEEDBACK_LEDGER_PATH` and `DEJAVU_MEMORY_STORE_PATH` in [intelligence.py](backend/app/routes/intelligence.py) (zero extra DB infrastructure; `.dejavu/state/` gitignored).
2. **Expanded 52-Query Held-Out Evaluation v2 (A/B/C/D Ablation):** Authored independent `dataset_heldout_v2.json` and `run_eval_v2.py`; **preserved all 5 v1 evaluation artifacts byte-for-byte** (SHA-256 verified).
   - `A` unscoped keyword: `P@1=0.750`, `P@3=0.385`, `R@3=0.779`, `MRR=0.779`, `env_leak=23`, `svc_leak=55`, `abstain=0.333`
   - `B` scoped keyword: `P@1=0.923`, `P@3=0.881`, `R@3=0.933`, `MRR=0.933`, `env_leak=0`, `svc_leak=0`, `abstain=0.933`
   - `C` scoped adaptive (no fb): `P@1=0.981`, `P@3=0.897`, `R@3=1.000`, `MRR=0.990`, `env_leak=0`, `svc_leak=0`, `abstain=1.000`
   - `D` scoped adaptive + feedback (incl. 5x adversarial vote-stuffing): `P@1=0.981`, `P@3=0.897`, `R@3=1.000`, `MRR=0.990`, `env_leak=0`, `svc_leak=0`, `abstain=1.000`
   - Honest failure reported: `q06` (`similar_symptom_diff_cause`) ranked recent boosted `v2-chk-pool-new` ahead of `v2-chk-seqscan`.
3. **Dependency Management:** Added [pyproject.toml](pyproject.toml) (project metadata, optional extras `privacy`/`capture`/`test`/`dev`, `pytest`/`ruff`/`mypy` config) and offline snapshot lockfile [lock-py312.txt](backend/requirements/lock-py312.txt) (82 pinned packages).
4. **Container & Web Security:** Added root [.dockerignore](.dockerignore) and [frontend/.dockerignore](frontend/.dockerignore); hardened [backend/Dockerfile](backend/Dockerfile) (`USER 10001:10001`, repo-root context, `HEALTHCHECK`, exec-form graceful SIGTERM), [frontend/Dockerfile](frontend/Dockerfile) (`npm ci`, `nginx-unprivileged:1.27-alpine`, `USER 101:101`, `HEALTHCHECK`), [docker-compose.yml](docker/docker-compose.yml) (`read_only: true`, `tmpfs`, `cap_drop: [ALL]`, `no-new-privileges:true`, resource limits, loopback-only ports, no Docker socket/privileged mode; `docker compose config` VALID), and [nginx.conf](frontend/nginx.conf) (CSP, `nosniff`, `DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` on `/api/`, `client_max_body_size 10m`, proxy timeouts).
5. **CI Hardening:** Updated [.github/workflows/tests.yml](.github/workflows/tests.yml) with `permissions: contents: read`, `run_eval_v2.py`, forbidden-file tracking guard, `ruff`/`mypy`/`pip-audit`/`npm audit`/`gitleaks` steps (zero secrets exposed to untrusted PRs).
6. **Frontend Bundle Code Splitting (Zero Redesign):** Added `React.lazy`/`Suspense` for `Experiences`, `RulesView`, and `CausalGraph` plus Vite `manualChunks`. **App entry chunk dropped `658.98 kB` → `106.57 kB` (`-83.8%`)**, zero Vite chunk warnings!

---

## Final Verification Summary

| Check | Result |
| --- | --- |
| `backend/.venv/bin/python -m pytest backend/tests -q` | **PASS — `356 passed, 0 failed` (`23s`, exit 0)** |
| Clean-dir offline restart persistence E2E | **PASS** — auth `401` → ingest → retrieve → feedback persisted → restart → score adjusted (`+0.20`) → guardrail draft requires human approval |
| `evals/run_eval_v2.py` | **PASS** — 52 queries, `0` cross-env / cross-service leaks in B/C/D |
| V1 eval artifact SHA-256 byte-for-byte check | **PASS** — all 5 files match original digests exactly |
| `npm run build --prefix frontend` | **PASS** — entry `106.57 kB` (`29.56 kB` gzip), 0 chunk-size warnings |
| `docker compose -f docker/docker-compose.yml config` | **PASS — VALID** *(image pull/build not run offline)* |
| Redacted secret scan & `git diff --check` | **PASS** — `tracked_hits=0`, `frontend_dist_hits=0`, `CLEAN` |
| `pip-audit`, `npm audit`, `ruff`, `mypy`, `gitleaks` | **UNVERIFIED (offline / not installed locally)** |

---

## Updated Engineering Maturity Score (Verified Evidence Only)

| Category | Base | P0 | P1 | P2 | **P3** | Max | Δ (P3) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Architecture | 8 | 9 | 11 | 12 | **13** | 15 | +1 |
| Functional correctness | 11 | 11 | 17 | 17 | **17** | 20 | 0 |
| AI and memory implementation | 7 | 8 | 9 | 13 | **14** | 15 | +1 |
| Security | 3 | 10 | 12 | 12 | **13** | 15 | +1 |
| Testing and reliability | 5 | 6 | 8 | 9 | **9** | 10 | 0 |
| Developer experience | 4 | 6 | 6 | 6 | **8** | 10 | +2 |
| Real-world usefulness | 6 | 6 | 7 | 8 | **8** | 10 | 0 |
| Documentation | 3 | 4 | 4 | 5 | **5** | 5 | 0 |
| **Total** | **47** | **60** | **74** | **82** | **87** | **100** | **+5** |

---

## Remaining Limitations & Owner Actions

- **Owner-gated Phase 0:** Rotate exposed credentials, run `git filter-repo` history cleanup, apply migration `010` to Supabase, inspect screenshots/pitch media.
- **Offline-unverified:** Live container image pull/build + `@sha256` base-image digest pinning, `pip-audit`/`npm audit`, `ruff`/`mypy`/`gitleaks` hosted CI run, live `google-genai` semantic embedding benchmark, live Slack Socket Mode, and desktop/mobile Playwright visual run (Chromium binary absent locally).
- **Multi-node scaling:** Local JSON file locking covers single-host workers; multi-host HA should store `FeedbackLedger` in Postgres/Supabase under migration `010`.
