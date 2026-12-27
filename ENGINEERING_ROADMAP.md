# Engineering Roadmap — DejaVu Ops V1 → Credible Open-Source Project

**Baseline:** The independent working-tree audit scored the candidate **62/100**. Earlier self-assessed scores are superseded. There is no post-remediation maturity score.

1. Contain current credential copies; owner rotates and reviews historical exposure before any distribution.
2. Close the tested offline, authorization, state, packaging, and dependency defects. Record partial or unverified claims in [FINAL_REMEDIATION_REPORT.md](FINAL_REMEDIATION_REPORT.md).
3. Verify the immutable release candidate, not a dirty working tree. Keep PyPI and production separate from the local demonstration.
4. Public deployment remains out of scope until multi-principal authorization, database migrations, provider integration, dependency and recovery proofs are independently verified.

## Phase 0: Emergency Containment & Repo Hygiene — **CODE COMPLETE (Owner Actions Pending)**

*Branch: `engineering/security-hardening` — see [SECURITY_REMEDIATION_REPORT.md](SECURITY_REMEDIATION_REPORT.md).*

1. **Rotate all exposed secrets immediately** (SEC-01) — **PENDING OWNER**:
   - Supabase legacy `service_role`/`anon` JWTs **and** `sb_secret_*`/`sb_publishable_*` keys (`c207a65`)
   - `GEMINI_API_KEY`, `HINDSIGHT_API_KEY`, `NOTIFICATION_SECRET`, `EXPERIENCE_REVIEW_SECRET`
   - See [CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md).
2. **Untrack secrets & junk from git index** — **DONE (history purge PENDING OWNER)**:
   - Untracked `14,267` files (`backend/.env`, `frontend/node_modules`, `**/__pycache__`, `frontend/dist`, `tmp/`); `14,412` → `145` files (`121.54 MiB` → `8.17 MiB`).
   - Strengthened `.gitignore` and sanitized `backend/.env.example` & `frontend/.env.example`.
   - Pitch materials (`dejavu_ops_pitch.{mp4,pptx}`) preserved pending owner approval.
   - History rewrite procedure ready in [GIT_HISTORY_CLEANUP_GUIDE.md](GIT_HISTORY_CLEANUP_GUIDE.md).
3. **Lock down Supabase RLS** (SEC-04) — **SQL READY (live DB rollout PENDING OWNER)**:
   - Created idempotent `backend/migrations/010_security_rls_hardening.sql` (RLS, `TO service_role`, `REVOKE ALL FROM PUBLIC, anon, authenticated`, `security_invoker = true` views, RPC execute grants, `warning_count NOT NULL`).
   - Updated `IncidentMemory` to prefer `SUPABASE_SERVICE_KEY` and initialize lazily.
4. **Fix path traversal in `rules.py`** (SEC-02) — **DONE**:
   - Strict `^[a-z0-9][a-z0-9-]{0,63}$` validation, bool-version check, symlink rejection, `relative_to()` containment, `ADMIN_API_TOKEN` gate on `adopt_rule`, and 16 regression tests.
5. **Fail-closed API/WS auth, Hindsight strict tag isolation, upload & error hardening** — **DONE**:
   - Added `backend/app/security.py` covering all 66 REST/WS endpoints (`321` tests passing).
   - Fixed Hindsight `tags_match="all_strict"`, local tag filtering, and credential redaction on retain.
   - Added 10 MiB cap + magic-byte validation on `/api/events/image`, restricted CORS, sanitized 500 errors, redacted git remote creds, and wrote `SECURITY.md`.

**Remaining Phase 0 exit criteria (owner):** key rotation, `git filter-repo` history purge, apply migration `010` to Supabase, online `pip-audit`/`npm audit`, visual check of screenshots/pitch files.

---

## Phase 1: Fix Confirmed Functional Bugs & Security Baseline (Days 2–4)

1. **Fix reproduced runtime bugs:**
   - `postmortem_engine.py` ↔ `gemini_service.py`: align warning keys (`action`/`similarity`), exclude self-incident in `_collect_warnings()`, guard `incident is None` in `export_as_markdown()`.
   - `cascade_prediction.py`: return `saved` from `_store_and_broadcast()`; fix falsy-zero bug (`if avg_time_accuracy is not None`); replace 24h loop with explicit event/manual trigger (or configurable interval).
   - `tools/dejavu_guardrail.py`: define `_git()` or import shared helper; read `NOTIFICATION_SECRET` from env var instead of `--secret`; enforce `https://` unless loopback; fix `suggested_math` field.
   - `experience_library.py`: remove `hasattr(exp, 'allocation')` bug; fix broken `github.com/example/...` URL and `resources.limits.db_pool_size` mismatch in `DEMO_EXPERIENCES[0]`; align `verification_status`/`review_status` in demo dicts.
   - `agents/`: fix `sys.path` (`..` → `../..`) so scripts run directly without `PYTHONPATH=.`.
   - `slack_listener.py`: rewrite using `AsyncApp` + authenticated `url_private` download + channel filtering on `file_shared` (or explicitly move under `examples/experimental/` and remove broken claims until tested live).
   - `screen_capture.py`: remove unthrottled keystroke full-screen capture (SEC-15) and fix deprecated `asyncio.get_event_loop()`.
   - `manifest.py`: populate `metadata_name_line`.
   - `outcome_classification.py`: fix `stabliz` typo and duplicate `stabilised`.
2. **Add API & WebSocket authentication** (SEC-03, SEC-09, SEC-13):
   - Single-team OSS mode: require bearer API token (or OIDC/JWT) across mutating/sensitive endpoints + WebSocket handshake; explicit `DEJAVU_DEV_NO_AUTH=true` flag for local demo only.
   - Disable `/api/demo/*` unless `ENABLE_DEMO_ROUTES=true`.
   - Remove hardcoded `FAKE_PREDICTION` from `/demo/replay` (or clearly return `is_synthetic: true` and keep out of live incident analytics).
3. **Harden input & transport boundaries** (SEC-06, SEC-07, SEC-08, SEC-14, SEC-16):
   - Change `POST /api/events/text` to accept JSON body (not query params).
   - Cap upload size (e.g., 5 MB), validate PNG/JPEG magic bytes, lower `PIL.Image.MAX_IMAGE_PIXELS`.
   - Apply mandatory credential redaction before storing/sending manual/Slack/Hindsight text.
   - Sanitize 500 error responses with correlation IDs; tighten CORS methods/headers.
4. **Add regression tests for every bug fixed above.**

**Exit criteria:** All Phase 1 bugs have failing-then-passing regression tests; unauthenticated requests to protected routes return 401; `gitleaks`, `ruff`, and pytest pass in CI.

---

## Phase 2: Architecture Consolidation & Real AI/Memory Engineering (Week 2)

1. **Eliminate fragmented state & add dependency injection:**
   - Replace module-level `IncidentMemory()`/`EventPipeline()`/`GeminiService()` across 5 routers with FastAPI lifespan singletons (`app.state` + `Depends`).
   - Lazy-initialize Supabase client so app imports cleanly without env vars (enabling clean CLI/OpenAPI/unit tests).
   - Reuse a singleton Supabase client inside `notification_storage.py` instead of creating one per query.
   - Replace all `datetime.utcnow()` calls with `datetime.now(timezone.utc)`.
2. **Migrate off EOL Gemini SDK:**
   - Replace deprecated `google-generativeai` with `google-genai`.
   - Verify and update `DEFAULT_GEMINI_MODEL` to an official GA model ID.
   - Use **structured outputs / JSON schema mode** instead of fragile `re.search(r'\{.*\}', ...)` parsing.
   - Remove hardcoded MySQL fallback text from `_harden_suggested_action()`.
3. **Fix & rigorously evaluate Hindsight integration:**
   - Pass explicit `tags_match="all_strict"` on `arecall`/`areflect` and attach `service`/`environment` tags in `retain_event()`.
   - Enforce exact tag filtering in local fallback (and remove silent `pass`).
   - Stop masking remote `aretain` errors as `retained: True`; log failures in `ExperienceAdvisor` (no bare `except: pass`).
   - Fix sticky `_bank_initialized = True` on error.
   - Stop calling append-only feedback "learning": either implement feedback-aware filtering/re-ranking in `ExperienceAdvisor` (e.g., boost/suppress matching lesson patterns with explicit thresholds) or document it honestly as *team annotation*.
   - Consolidate overlapping retrieval paths (`WarningSystem` vs `HindsightMemoryService` vs `ExperienceAdvisor`) with a clear documented contract.
4. **Build an offline AI/Retrieval Evaluation Harness (`evals/`):**
   - Curate 30–50 realistic synthetic incident scenarios (positive, negative, ambiguous, cross-service distractors).
   - Measure **Precision@k, Recall@k, cross-service leakage rate (= 0%), and outcome-classification F1** in CI — zero fake metrics, reproducible numbers in `README.md`.
5. **Decompose `App.jsx` (1,409 lines) & fix frontend state bugs:**
   - Deduplicate incoming WS events by `event.id`; unsubscribe when switching incidents.
   - Remove redundant 5s/10s polling when WS is healthy (poll only on disconnect/reconnect).
   - Split `App.jsx` into focused views/hooks (`useIncidentSocket`, `IncidentWorkspace`, `TimelinePanel`, `PostMortemView`, `AiAnalysisView`).
   - Delete dead components (`ParticleField.jsx`, `PredictionBar.jsx`, `ReasoningCanvas.jsx`).
   - Add code splitting (`React.lazy`) to drop initial JS chunk well below 500 kB.
   - Replace static `"LOCAL REDACTION ON"` footer with accurate per-source status badge.

**Exit criteria:** Single DI graph; zero `google-generativeai` deprecation warnings; reproducible retrieval benchmark published in `evals/README.md`; cross-service leakage test = 0%.

---

## Phase 3: Reproducible DX, Packaging & CI/CD Security (Week 3)

1. **Modern Python packaging & lockfile:**
   - Add `pyproject.toml` (with `ruff`, `mypy`, `pytest`, `pytest-cov` config) and remove conflicting `dev.txt`/`test.txt` pins.
   - Commit a locked dependency file (`uv.lock` or `pip-compile` hashed requirements).
   - Make `presidio` an explicit optional extra (`[privacy]`) with documented spaCy model install step.
2. **Fix Docker & deployment reproducibility:**
   - Add `.dockerignore` files; switch backend `Dockerfile` build context to repo root so `.dejavu/`, `deploy/`, and `tools/` are packaged properly.
   - Run containers as non-root `USER`, add `HEALTHCHECK`, use `npm ci` in `frontend/Dockerfile`, and add security headers + `client_max_body_size` to `frontend/nginx.conf`.
3. **Upgrade CI pipeline (`.github/workflows/`):**
   - Add `gitleaks` (secret scanning), `ruff` (lint/format), `mypy` (typing on `guardrails/`), `pip-audit`, `npm audit --audit-level=high`, and `pytest --cov`.
   - Fix Playwright config to bind ephemeral/free ports and support clean offline execution.
4. **Fix docs & remove drift:**
   - Correct `vector(768)` references in `README.md` and `docs/ARCHITECTURE.md`.
   - Remove `imported_experiences` unused table or document future deprecation.
   - Add `CONTRIBUTING.md`, `SECURITY.md` (vulnerability reporting), and short ADRs explaining *advisory vs. deterministic guardrails* and *trusted-base CI*.

**Exit criteria:** Fresh clone + `docker compose up --build` works end-to-end with zero manual hacks; green CI with lint, typecheck, coverage, secret scan, and dependency audit.

---

## Phase 4: Real-World OSS Extensibility (Week 4+)

*This is what turns a good portfolio repo into a genuinely useful tool engineers star and adopt.*

1. **Pluggable Guardrail Rule Registry:**
   - Extract a clean `RuleClass` protocol (`validate`, `evaluate`, `suggest_fix`).
   - Ship **3 genuinely useful K8s rule classes**:
     1. `k8s-deployment-db-pool` (existing rollout surge connection budget)
     2. `k8s-deployment-resources` (require memory/CPU requests & limits + optional ceiling)
     3. `k8s-deployment-pdb-probes` (readiness/liveness probes + `maxUnavailable` guard for prod)
2. **Dynamic Target Discovery & CLI-first Experience:**
   - Package `tools/dejavu_guardrail.py` as an installable CLI (`dejavu-guardrail` entry point via `pyproject.toml`) usable without running FastAPI or Supabase.
   - Support multi-service rules in the UI (stop hardcoding `checkout-api`/`prod`).
   - Support Kustomize/Helm rendered stdin (`helm template ... | dejavu-guardrail check --stdin`).
3. **Recruiter-Ready README & Clean Demo:**
   - Lead with a 30-second CLI demo GIF (verified with no secrets), clean architecture diagram, honest limitations, reproducible `evals/` table, and one-command local quickstart (`docker compose up` or `pip install -e .`).
   - Replace placeholder repo URLs with the real project repository.

---

## Priority Matrix

| Priority | Phase | Impact | Effort |
| --- | --- | --- | --- |
| P0 | Phase 0 (secret rotation, git purge, RLS, path traversal, remove `node_modules`) | **Critical** | Low (half day) |
| P1 | Phase 1 (reproduced crashes, auth, query-param/upload/redaction fixes) | **High** | Medium (2–3 days) |
| P2 | Phase 2 (DI, `google-genai`, Hindsight scoping & evals, `App.jsx` refactor) | **High** | High (1 week) |
| P3 | Phase 3 (lockfile, Docker, CI security gates, doc truth) | **Medium–High** | Medium (3–4 days) |
| P4 | Phase 4 (pluggable rule classes, installable CLI, Helm stdin, README polish) | **High (OSS/Hiring)** | High (1+ week) |
