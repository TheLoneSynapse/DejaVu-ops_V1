# Changelog

## 1.0.0a1 candidate — Phase 7 (unreleased)

- Sanitized credential copies in current publication inputs; historical exposure and owner rotation remain open.
- Split administrator memory intake from reviewer attestation; derive API feedback identity and outcome on the server.
- Added scoped legacy event retrieval migration, offline incident create/list/update, and the structured evidence UI.
- Reuse locked local memory, reject a second backend owning the same state directory, and mount persistent Compose state.
- Redact model inputs and restrict provider transport; make the wheel SDK-only and require a trusted checkout for benchmark evaluation.
- Upgraded Vite. Pillow has no available fixed release for the remaining advisory; screen image upload is disabled by default.



All notable changes to DejaVu Ops are documented here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> **Note:** Changes on branch `engineering/security-hardening` are currently uncommitted pending owner approval, credential rotation, and Git history cleanup. Recommended tag upon approval: **`v1.0.0-alpha.1`** (experimental).

## [Unreleased] — `engineering/security-hardening`

### Phase 5 — Presentation, Developer Experience & Release Polish
- Unified `_validate_ext_name()` (`^[a-z][a-z0-9_-]{1,63}$`) inside `GuardrailRegistry.register()`.
- Added `threading.RLock` + cross-process `fcntl.flock` and reload-under-lock merge to `LocalJsonMemoryStore.save()` (preventing lost updates or stale-handle clobbering across concurrent processes); added `backend/tests/test_phase5_polish.py`.
- Removed unsupported `% confidence` displays and static `OCR REDACTION ON` / `Redacted context` claims in `App.jsx`, `Experiences.jsx`, `PredictionModal.jsx`, `TimelineView.jsx`, and `CausalGraph.jsx`.
- Updated `HindsightBar.jsx` to surface genuine `Auth required`, `Unavailable`, `Connecting`, `Hindsight Cloud`, and `Memory · Local offline` states instead of swallowing errors.
- Fixed `EmptyState.jsx` mobile responsiveness (`grid-cols-1 sm:grid-cols-3`).
- Rewrote `README.md` with honest limitations, architecture diagram, 5-minute offline quick start, exact v1/v2 benchmark results, security boundaries, and documentation index.
- Added `CHANGELOG.md`, `FRONTEND_IMPLEMENTATION_REPORT.md`, `DEVELOPER_EXPERIENCE_REPORT.md`, and `RELEASE_READINESS.md`.

### Phase 4 — Developer Extensibility & Toolkit Packaging
- Added public offline Python SDK `dejavu_ops` (`DejaVuClient`, `LocalJsonMemoryStore`, typed error hierarchy) reusing `backend/app` with zero duplicated engine.
- Added 6 explicit `@runtime_checkable` extension protocols with `reviewed=True`, `_ScopeGuardedRetriever`, and `_RedactingNotificationAdapter` (`dejavu_ops/extensions.py`).
- Added pluggable `GuardrailRegistry` with `k8s-deployment-db-pool`, `k8s-deployment-resources`, `config-threshold`, and declarative `custom-policy` (`dejavu_ops/guardrails.py`).
- Extended `tools/dejavu_guardrail.py` / `dejavu-guardrail` with 8 JSON toolkit subcommands (`config-check`, `health`, `ingest`, `retrieve`, `feedback`, `export`, `eval`, `eval-rule`).
- Configured PEP 639 packaging metadata and explicit setuptools allowlist in `pyproject.toml`.
- Added 7 runnable examples (`examples/`) and 6 developer guides (`QUICKSTART.md`, `SDK_REFERENCE.md`, `CLI_REFERENCE.md`, `EXTENSION_DEVELOPMENT.md`, `CONTRIBUTING.md`, `TROUBLESHOOTING.md`).

### Phase 3 — Durable Memory, Evaluation v2 & Deployment Hardening
- Upgraded `FeedbackLedger` with `RLock` + `fcntl.flock` + atomic `mkstemp`/`fsync`/`os.replace`, fail-loud corruption handling, and rollback.
- Added 52-query held-out v2 A/B/C/D retrieval ablation (`evals/dataset_heldout_v2.json`, `evals/run_eval_v2.py`) while preserving v1 artifacts byte-for-byte.
- Added hardened non-root Dockerfiles, read-only Compose config, `.dockerignore` files, Nginx CSP/`no-store` headers, and least-privilege GitHub Actions workflow.
- Code-split frontend (`React.lazy` + Vite `manualChunks`), shrinking main entry chunk `658.98 → 106.57 kB`.

### Phase 2 — Incident Intelligence & Adaptive Retrieval
- Migrated from deprecated `google-generativeai` to lazy `google-genai` adapter (`backend/app/services/ai_provider.py`) with offline deterministic and OpenAI-compatible modes.
- Added fact-vs-hypothesis `IncidentMemoryRecord`, strictly scoped `AdaptiveRetriever`, bounded duplicate-safe reversible `FeedbackLedger`, and evidence-backed `prevention.py`.
- Added offline v1 dev + held-out benchmark harness (`evals/`).
- Extracted `OperatorAuthBar.jsx`, `TimelineView.jsx`, `EmptyState.jsx`, and `NewIncidentModal.jsx` from `App.jsx`.

### Phase 1 — Functional Remediation & API Contracts
- Reproduced and resolved 8 confirmed functional bugs with regression tests (`postmortem_engine.py`, self-warning exclusion, `CascadePredictionService`, CLI `_git()`, async Slack listener, bounded attachment download, `agents/` import paths, `experience_library.py` rules).
- Added shared `runtime.py` singletons, JSON-body `POST /api/events/text`, honest Hindsight persistence states, and minimal authenticated frontend API integration.

### Phase 0 — Emergency Security Containment & Hygiene
- Untracked `14,267` files (`backend/.env`, `frontend/node_modules`, `__pycache__`, `frontend/dist`, `tmp/`); hardened `.gitignore` and `.env.example` files.
- Fixed `SEC-02` path traversal and symlink escapes in `backend/app/guardrails/rules.py`.
- Added fail-closed auth (`backend/app/security.py`) across all 66 REST/WebSocket endpoints, upload limits, CORS allowlists, sanitized 500 errors, and Hindsight `tags_match="all_strict"`.
- Added idempotent Supabase RLS hardening migration `backend/migrations/010_security_rls_hardening.sql`.
- Added `SECURITY.md`, `CREDENTIAL_ROTATION_GUIDE.md`, `GIT_HISTORY_CLEANUP_GUIDE.md`, and `SECURITY_REMEDIATION_REPORT.md`.

## [0.1.0-hackathon] — `87771e9` (base commit)
- Initial HackWithHyderabad 4.0 prototype by APEX SYNAPSE.
