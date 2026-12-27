# Integration Verification — Phase 1

**Date:** 2026-12-27  
**Environment:** Offline local sandbox (no external network, no paid LLM APIs, no live Supabase, no live Slack).

> **Honesty boundary:** Every test below uses deterministic local substitutes or checked-in fixtures. Synthetic offline verification does **not** prove live Gemini quotas, live Hindsight Cloud latency, live Slack Socket Mode delivery, or live Supabase migration state.

---

## Verification Commands & Results

| Check | Command | Result |
| --- | --- | --- |
| Pre-fix bug reproduction | `backend/.venv/bin/python -m pytest backend/tests/test_phase1_regressions.py -v` *(before fixes)* | **7 failed / 7** — reproduced every targeted bug cleanly |
| Full backend + regression + failure + E2E suite | `backend/.venv/bin/python -m pytest backend/tests -q` | **PASS — `339 passed, 0 failed, 11 warnings in 18.04s`** (298 baseline + 23 Phase 0 + 18 Phase 1) |
| Guardrail CLI `--help` / `notify --help` | `python3 tools/dejavu_guardrail.py --help` / `notify --help` | **PASS** (`--secret` marked deprecated, `--allow-insecure-local` documented) |
| Guardrail CLI `check` | `python3 tools/dejavu_guardrail.py check --rules .dejavu/rules --rule checkout-db-pool-budget --head .` | **PASS (exit 0)** — `17 x 9 = 153 <= 160` (7 spare) |
| Guardrail CLI `demo` | `python3 tools/dejavu_guardrail.py demo --rules .dejavu/rules` | **PASS (exit 0)** — unsafe `255 > 160` FAIL, fixed `153 <= 160` PASS |
| Guardrail CLI `notify` missing secret | `env -u NOTIFICATION_SECRET python3 tools/dejavu_guardrail.py notify --app-url https://example.invalid` | **PASS (exit 2)** — refuses without env var |
| Frontend production build | `npm run build --prefix frontend` | **PASS** (`4.66s`, `dist/assets/index-DfmJ7j7n.js` 657.05 kB; Vite chunk warning > 500 kB) |
| Redacted secret scan | Tracked source + `frontend/dist` scan | **PASS** — `tracked_hits=0`, `frontend_dist_hits=0` |
| Whitespace / conflict check | `git diff --check` | **PASS — CLEAN** |

---

## Failure-Handling Scenarios Verified (`test_phase1_failure_handling.py`)

| # | Scenario | Expected Behavior | Verified |
| ---: | --- | --- | --- |
| 1 | Missing credentials | HTTP `401` (or `503` if unconfigured) | Yes |
| 2 | Unavailable Supabase | HTTP `503` (never fakes saved record) | Yes |
| 3 | Unavailable Hindsight | `retained: false, persisted: false, cached: true, mode: "unavailable"`, `_bank_initialized` stays `False` | Yes |
| 4 | AI provider failure | Heuristic extraction fallback; honest manual-verification text (no MySQL `SHOW STATUS` fabrication) | Yes |
| 5 | Invalid incident payload | Query-param-only, empty content, and invalid UUID return HTTP `422` | Yes |
| 6 | Empty incident memory / 0-min error | `total_predictions == 0`, `avg_time_accuracy_minutes == None`; exact prediction returns `0.0` (not `None`) | Yes |
| 7 | Duplicate events | Advisor suppresses duplicate warnings for same incident/lesson revision | Yes |
| 8 | Cross-environment retrieval | `prod` approval never matches `staging` incident; Hindsight enforces `tags_match="all_strict"` | Yes |
| 9 | Notification failure / insecure URL | Remote `http://` URL rejected with exit code `2` | Yes |
| 10 | Invalid guardrail YAML / missing env | Returns `NEEDS_REVIEW` (never guesses or passes) | Yes |
| 11 | Concurrent incident ingestion | 5 concurrent `advisor.match` calls produce exactly 1 advisory | Yes |
| 12 | Full offline E2E lifecycle | Seed → approve → scope → match → draft (no `N/A`) → admin adopt → evaluate FAIL/PASS → ingest notification | Yes |
| 13 | Shared runtime singletons | `incidents`, `events`, `postmortems`, and `predictions` share identical `memory`/`pipeline`/`prediction_service` instances | Yes |

---

## Unverified (Requires Live / Networked Environment)

- Live Gemini API model availability & response quality (`gemini-3.5-flash-lite` vs GA model name).
- Live Hindsight Cloud (`aretain` / `arecall` / `areflect`) behavior with `tags_match="all_strict"`.
- Live Slack Socket Mode event handling & `url_private` image download against a real Slack workspace.
- Live Supabase execution of migrations `001`–`010`.
- Online CVE scans (`pip-audit` and `npm audit --audit-level=high`).
- Browser Playwright E2E (local Chromium binary missing).
