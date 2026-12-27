# Security Remediation Report — Phase 0 (`engineering/security-hardening`)

**Date:** 2026-12-27  
**Branch:** `engineering/security-hardening` (uncommitted working tree; no commits, pushes, force-pushes, or history rewrites performed)  
**Secret disclosure guarantee:** Zero secret values printed, tested, transmitted, or written.  
**Related guides:** [CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md) · [GIT_HISTORY_CLEANUP_GUIDE.md](GIT_HISTORY_CLEANUP_GUIDE.md) · [SECURITY.md](SECURITY.md) · [ENGINEERING_ROADMAP.md](ENGINEERING_ROADMAP.md)

---

## Executive Summary

Phase 0 emergency security remediation hardened the repository across credential containment, path traversal, fail-closed authentication/authorization, Hindsight cross-tenant scoping, Supabase RLS migration preparation, and repository hygiene — **without redesigning the UI, deleting pitch materials, modifying live Supabase, calling external APIs, or committing/pushing**.

- **Tracked files reduced:** `14,412` → `145` (**-14,267 files, -99.0%**)
- **Tracked content size reduced:** `121.54 MiB` → `8.17 MiB` (**-113.37 MiB, -93.3%**)
- **Test suite:** `298` → **`321 passed, 0 failed`** (`19.62s`, 8 existing deprecation warnings)
- **Verified maturity score:** **`47 / 100` → `60 / 100` (+13)** (strict evidence-only scoring; key rotation, git history purge, and live DB migration `010` remain owner-gated)

---

## Finding-by-Finding Status (`SEC-01`–`SEC-18`)

| ID | Original Severity | Status | Evidence / Notes |
| --- | --- | --- | --- |
| SEC-01 | CRITICAL | **PARTIALLY RESOLVED** | `backend/.env` untracked (`git rm --cached`), `.gitignore` hardened, `.env.example` files sanitized, **0 real-like secrets in tracked source or `frontend/dist`**. **Owner action still required:** manual key rotation ([CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md)) and approved history rewrite ([GIT_HISTORY_CLEANUP_GUIDE.md](GIT_HISTORY_CLEANUP_GUIDE.md)). Note: deep archive/history scan also caught `sb_publishable_*` and `sb_secret_*` in commit `c207a65`. |
| SEC-02 | CRITICAL | **RESOLVED** | Strict `RULE_ID_RE = ^[a-z0-9][a-z0-9-]{0,63}$`, boolean-version rejection, directory/file symlink rejection, and `relative_to()` containment in `backend/app/guardrails/rules.py`; `DraftRequest.rule_id` regex in `routes/guardrails.py`; `adopt_rule` now requires `ADMIN_API_TOKEN`. Verified by 16 regression cases (including symlink dir & symlink file attacks). |
| SEC-03 | CRITICAL | **RESOLVED** | Fail-closed auth (`backend/app/security.py`) applied to all 66 REST/WebSocket endpoints (`GET /health` remains public). Unconfigured secrets return **503**, invalid/missing tokens return **401/403**, distinct tokens enforce separation of duties (`API_ACCESS_TOKEN`, `ADMIN_API_TOKEN`, `EXPERIENCE_REVIEW_SECRET`, `NOTIFICATION_SECRET`), WebSocket rejects unauthorized tokens and disallowed `Origin` (code `1008`). Verified by positive + negative auth tests. *Note: frontend UI token prompt/proxy integration deferred to Phase 1/2 per no-UI-redesign scope.* |
| SEC-04 | CRITICAL | **PARTIALLY RESOLVED** | Prepared idempotent [010_security_rls_hardening.sql](backend/migrations/010_security_rls_hardening.sql) fixing RLS, policies (`TO service_role`), grants (`REVOKE ALL FROM PUBLIC, anon, authenticated`), views (`security_invoker = true`), RPC execute grants, and `warning_count NOT NULL`; updated `IncidentMemory` to prefer `SUPABASE_SERVICE_KEY`. **Live Supabase database was NOT modified** (awaiting owner rollout). Structural SQL test passes offline. |
| SEC-05 | HIGH | **RESOLVED** | `hindsight_service.py` now passes `tags_match="all_strict"` on `arecall`/`areflect`, enforces all-tag filtering in local fallback, adds `service`/`environment` tags in `retain_event()`, and stops latching `_bank_initialized = True` on failure. `event_pipeline.py` scopes retain/recall using advisor context and refuses unscoped recall. Verified by regression tests. |
| SEC-06 | HIGH | **PARTIALLY RESOLVED** | Deterministic credential redaction now runs before `hindsight_service.retain_event()` and `POST /api/hindsight/retain` (verified by test). Manual/Slack text passed to Gemini/Supabase still awaits mandatory redaction gate (Phase 1); `presidio` not installed in local `.venv`. |
| SEC-07 | HIGH | **RESOLVED** | `POST /api/events/image` now caps reads at 10 MiB (HTTP `413`) and validates image magic bytes PNG/JPEG/WEBP/GIF (HTTP `415`). Verified by regression tests. |
| SEC-08 | HIGH | **BLOCKED** | Changing `POST /api/events/text` from query params to JSON body is a breaking client contract change touching `frontend/src/services/api.js` and `agents/screen-capture/capture.py` (queued for Phase 1). |
| SEC-09 | HIGH | **RESOLVED** | `POST /api/guardrails/notifications/preferences` and `/preferences/test` now require `ADMIN_API_TOKEN` (`503` unconfigured, `403` invalid or API-only token). Verified by negative auth tests. |
| SEC-10 | MEDIUM | **UNVERIFIED** | `.dockerignore` and non-root `USER` / `HEALTHCHECK` changes not yet applied (queued for Phase 3). |
| SEC-11 | MEDIUM | **BLOCKED** | Moving `NOTIFICATION_SECRET` from `--secret` CLI flag to env var changes `.github/workflows/guardrail.yml` and CLI contract (queued for Phase 1). |
| SEC-12 | MEDIUM | **UNVERIFIED** | Nginx security headers & upload body cap queued for Phase 3. |
| SEC-13 | MEDIUM | **RESOLVED** | `/api/demo/*` now requires both `require_api_auth` and `ENABLE_DEMO_ROUTES=true` (defaults to `false` → HTTP `403`). `/api/predictions/generate/{id}`, `/api/postmortems/generate/{id}`, and `/api/hindsight/reflect` require `API_ACCESS_TOKEN`; `/api/hindsight/retain` requires `ADMIN_API_TOKEN`. |
| SEC-14 | MEDIUM | **RESOLVED** | Sanitized raw exception leakage in `incidents.py`, `events.py`, `postmortems.py`, `predictions.py`, and `experiences.py` (logged server-side, generic HTTP 500 messages returned). |
| SEC-15 | MEDIUM | **UNVERIFIED** | `KeystrokeTriggeredCapture` removal/refactor queued for Phase 1. |
| SEC-16 | LOW | **RESOLVED** | `main.py` CORS `allow_methods` and `allow_headers` restricted from `["*"]` to explicit allowlists. |
| SEC-17 | LOW | **RESOLVED** | `/api/guardrails/integration` now requires `API_ACCESS_TOKEN` and strips any embedded URL credentials (`://[REDACTED]@`). |
| SEC-18 | LOW | **UNVERIFIED** | Binary screenshots (`docs/screenshots/*.png`) and pitch deck/video (`dejavu_ops_pitch.{mp4,pptx}`) require manual visual/metadata inspection before public release. Pitch files were **preserved** as instructed. |

---

## Endpoint Authorization Inventory (67 Total Routes)

| Classification | Mechanism | Routes |
| --- | --- | --- |
| **Public** | None (non-sensitive liveness only) | `GET /health` |
| **Authenticated (Workspace)** | `API_ACCESS_TOKEN` (`Authorization: Bearer` or `X-API-Key`; WS also supports `Sec-WebSocket-Protocol: bearer.<token>` + `Origin` check) | `GET/POST/PATCH /api/incidents/*` (except `DELETE`), `POST/GET /api/events/*`, `POST/GET /api/postmortems/*`, `GET/POST /api/predictions/*`, `GET /api/guardrails/{rules,incidents,integration,notifications/preferences}`, `POST /api/guardrails/{rules/draft,rules/drafts,extract,evaluate}`, `GET/POST/PUT /api/experiences/*` (except `review` & `DELETE`), `GET /api/hindsight/status`, `POST /api/hindsight/{recall,reflect}`, `WS /ws/{client_id}` |
| **Administrative** | `ADMIN_API_TOKEN` (`X-Admin-Token` or `Authorization: Bearer`; never accepts `API_ACCESS_TOKEN`) | `POST /api/guardrails/rules/adopt`, `POST /api/guardrails/notifications/preferences`, `POST /api/guardrails/notifications/preferences/test`, `DELETE /api/incidents/{id}`, `DELETE /api/experiences/{id}`, `POST /api/hindsight/retain` |
| **Demo (Disabled by Default)** | `API_ACCESS_TOKEN` **AND** `ENABLE_DEMO_ROUTES=true` | `POST /api/demo/{seed,seed-warnings,dejavu-scenario,replay}` |
| **Specialized Secret** | Distinct constant-time secrets | `PUT /api/experiences/{id}/review` (`X-Experience-Review-Key` == `EXPERIENCE_REVIEW_SECRET`), `POST /api/guardrails/notifications/ingest` (`X-Notification-Secret` == `NOTIFICATION_SECRET`) |

---

## Verification Results

| Check | Result |
| --- | --- |
| `backend/.venv/bin/python -m pytest backend/tests -q` | **PASS — `321 passed, 0 failed, 8 warnings in 19.62s`** (298 existing + 23 new Phase 0 security tests) |
| `npm run build --prefix frontend` | **PASS** — built in `5.47s` (`dist/assets/index-*.js` 655.93 kB, warning > 500 kB) |
| `npm audit --prefix frontend` | **UNVERIFIED (offline)** — `getaddrinfo EAI_AGAIN registry.npmjs.org` (no network in sandbox) |
| `pip-audit` | **UNVERIFIED (offline)** — not installed in `.venv` & no network access |
| Redacted secret scan (tracked source + `frontend/dist`) | **PASS — `0` real-like hits, `0` backend env-var names in frontend bundle** |
| Deep disk/archive/git-history scan (no values printed) | Documented in [CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md) (`c207a65`, `71e9eef`, `87771e9`, `64c9a2e`, `2457bc7`; `.pptx` XML clean) |
| `git diff --check` | **PASS — CLEAN** |
| Repo hygiene (`git ls-files`) | **PASS — `145` tracked files, `0` forbidden artifacts** (down from `14,412` / `121.54 MiB` → `8.17 MiB`) |
| Offline Playwright / live install reproducibility | **UNVERIFIED** — Chromium binary missing locally; `npm ci` requires network/cache |

---

## Updated Engineering Maturity Score (Verified Evidence Only)

| Category | Audit Baseline | After Phase 0 | Max | Change |
| --- | ---: | ---: | ---: | ---: |
| Architecture | 8 | **9** | 15 | +1 (fail-closed `security.py`, lazy `IncidentMemory`, 99% bloat removed) |
| Functional correctness | 11 | **11** | 20 | 0 (Phase 1 runtime bug fixes intentionally deferred) |
| AI and memory implementation | 7 | **8** | 15 | +1 (strict Hindsight tag isolation, redaction gate, non-sticky bank init) |
| Security | 3 | **10** | 15 | +7 (SEC-02/03/05/07/09/13/14/16/17 fixed; migration `010` ready; rotation/purge pending) |
| Testing and reliability | 5 | **6** | 10 | +1 (23 new security regression & negative auth tests) |
| Developer experience | 4 | **6** | 10 | +2 (14,267 artifacts untracked, `.gitignore`, `.env.example`, `SECURITY.md`) |
| Real-world usefulness | 6 | **6** | 10 | 0 |
| Documentation | 3 | **4** | 5 | +1 (security/rotation/cleanup guides & policy added) |
| **Total** | **47** | **60** | **100** | **+13** |

---

## Pending Owner Actions Before Merging

1. **Rotate all exposed credentials** per [CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md).
2. **Approve & execute Git history cleanup** per [GIT_HISTORY_CLEANUP_GUIDE.md](GIT_HISTORY_CLEANUP_GUIDE.md).
3. **Review & apply `backend/migrations/010_security_rls_hardening.sql`** to Supabase (ensure `SUPABASE_SERVICE_KEY` is configured on backend only).
4. **Visually verify** `docs/screenshots/*.png` and `dejavu_ops_pitch.{mp4,pptx}` contain no real secrets/emails.
5. **Run online CVE audits** (`pip-audit` and `npm audit --audit-level=high`) on a networked machine.
6. **Note on UI auth wiring:** Because Phase 0 enforced fail-closed auth without redesigning the UI, decide in Phase 1 how operators supply `API_ACCESS_TOKEN` / `ADMIN_API_TOKEN` in the browser (e.g., BFF session cookie or minimal token gate — never `VITE_*`).
