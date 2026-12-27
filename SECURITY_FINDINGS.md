# Security Findings — DejaVu Ops V1

**Audit date:** 2026-12-27  
**Classification:** Internal Remediation Report  
**Secret redaction guarantee:** **Zero secret values, tokens, keys, URLs, or JWT payloads are printed in this report.** Only file paths, line numbers, variable names, pattern classifications, lengths, and commit hashes are recorded.

---

## Summary Table

| ID | Severity | Status | Title | Primary Location |
| --- | --- | --- | --- | --- |
| SEC-01 | **CRITICAL** | Confirmed | Real-format credentials committed to tracked `backend/.env` & git history | `backend/.env`; commits `c207a65`, `71e9eef`, `87771e9`, `64c9a2e`, `2457bc7` |
| SEC-02 | **CRITICAL** | Confirmed (Reproduced) | Arbitrary `.json` file write / path traversal via unvalidated `rule_id` | `backend/app/guardrails/rules.py:65,289` via `POST /api/guardrails/rules/adopt` |
| SEC-03 | **CRITICAL** | Confirmed | Missing authentication & authorization across core REST & WebSocket APIs | `backend/app/routes/{incidents,events,postmortems,predictions,demo,experiences,guardrails,hindsight,websocket}.py` |
| SEC-04 | **CRITICAL** | Confirmed | Broken or disabled Supabase Row Level Security (RLS) on tables `001`–`006` | `backend/migrations/{001,002,005,006}_*.sql` |
| SEC-05 | **HIGH** | Confirmed | Cross-service & cross-environment memory leakage in Hindsight | `backend/app/services/hindsight_service.py:271,299-301,334`; `event_pipeline.py:224` |
| SEC-06 | **HIGH** | Confirmed | Unredacted incident/Slack/manual text sent to Gemini, Supabase, and Hindsight | `backend/app/services/event_pipeline.py:44,211`; `routes/hindsight.py:39` |
| SEC-07 | **HIGH** | Confirmed | Unbounded image upload in memory (OOM / DoS) + no content-type validation | `backend/app/routes/events.py:102` |
| SEC-08 | **HIGH** | Confirmed | Sensitive incident text transmitted in URL query parameters | `backend/app/routes/events.py:59-64`; `frontend/src/services/api.js:21-24` |
| SEC-09 | **HIGH** | Confirmed | Unauthenticated Slack message spoofing / spam via preferences test endpoint | `backend/app/routes/guardrails.py:678-695` |
| SEC-10 | **MEDIUM** | Confirmed | Missing `.dockerignore` and root container execution | `backend/Dockerfile`, `frontend/Dockerfile` |
| SEC-11 | **MEDIUM** | Confirmed | `NOTIFICATION_SECRET` passed via CLI flag `--secret` & no HTTPS enforcement | `.github/workflows/guardrail.yml:91`; `tools/dejavu_guardrail.py:489,553` |
| SEC-12 | **MEDIUM** | Confirmed | Missing HTTP security headers & upload body limit in Nginx | `frontend/nginx.conf` |
| SEC-13 | **MEDIUM** | Confirmed | Unauthenticated LLM/embedding cost-abuse endpoints (`/api/demo/*`, `/reflect`) | `backend/app/routes/demo.py`; `routes/hindsight.py:63`; `routes/predictions.py:44` |
| SEC-14 | **MEDIUM** | Confirmed | Raw exception leakage in HTTP error responses | `routes/{events,experiences,incidents,postmortems,predictions}.py` |
| SEC-15 | **MEDIUM** | Confirmed | `KeystrokeTriggeredCapture` acts as unthrottled full-screen keylogger | `backend/app/services/screen_capture.py:92-128` |
| SEC-16 | **LOW** | Confirmed | Permissive CORS with `allow_credentials=True` + wildcard methods/headers | `backend/app/main.py:130-136` |
| SEC-17 | **LOW** | Confirmed | Unredacted `git remote get-url origin` and HEAD SHA exposed via API | `backend/app/routes/guardrails.py:540-544` |
| SEC-18 | **LOW** | Confirmed | Potential PII/secrets in committed screenshots/pitch decks (needs manual review) | `docs/screenshots/*.png`, `dejavu_ops_pitch.{mp4,pptx}` |

---

## Detailed Findings

### SEC-01 [CRITICAL] — Credentials Committed in `backend/.env` and Git History
- **Evidence (values strictly redacted):**
  - `backend/.env` is **tracked by git** even though `.gitignore:2` lists `backend/.env` (`.gitignore` does not untrack already-committed files).
  - Secret scanner & JWT claim inspection (values never printed) confirmed:
    - `GEMINI_API_KEY`: `AQ.`-prefix API key, len=53 — present in `c207a65`, `71e9eef`, `HEAD`, local working tree.
    - `SUPABASE_URL`: `https://<20-char-ref>.supabase.co`, len=40 — present in `c207a65`, `71e9eef`, `HEAD`, local working tree.
    - `SUPABASE_KEY`: JWT (`role=anon`, `iss=supabase`, `exp=2113179820`), len=208 — present in `71e9eef`, `HEAD`, local working tree (46-char key in `c207a65`).
    - **`SUPABASE_SERVICE_KEY`**: JWT (**`role=service_role`**, `iss=supabase`, `exp=2113179820`), len=219 — present in `71e9eef`, `HEAD`, local working tree (41-char key in `c207a65`). **Bypasses all RLS policies; grants full DB admin access.**
    - `NOTIFICATION_SECRET`: 32-char hex — present in `71e9eef`, `HEAD`, `64c9a2e`, `2457bc7` (`origin/main`), local working tree.
    - `EXPERIENCE_REVIEW_SECRET`: 32-char hex — present in `71e9eef`, `HEAD`, `64c9a2e`, `2457bc7` (`origin/main`), local working tree.
    - `HINDSIGHT_API_KEY`: API key, len=53 — present in `c207a65`, `71e9eef`, `HEAD`, local working tree.
    - `HINDSIGHT_BASE_URL`: `https://...hindsight.ai`, len=24 — present in `c207a65`, `71e9eef`, `HEAD`, `64c9a2e`, `2457bc7`, local working tree.
    - `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `SLACK_SIGNING_SECRET`: confirmed placeholder strings (len=25).
  - **Incomplete cleanup on `origin/main`:** Commits `64c9a2e` ("Remove sensitive API keys from .env file") and `2457bc7` ("Clear") replaced some keys in the latest snapshot only. They **left `NOTIFICATION_SECRET` and `EXPERIENCE_REVIEW_SECRET` committed** and did **not** rewrite git history.
- **Impact:** Anyone with read access to the repository or its clone history gains full administrative access to the Supabase project (`service_role`), Gemini API billing/quota, Hindsight memory bank, guardrail notification ingestion, and experience review approval.
- **Remediation:**
  1. **Immediately rotate/revoke ALL exposed keys** (Supabase service/anon/JWT secret, Gemini API key, Hindsight API key, `NOTIFICATION_SECRET`, `EXPERIENCE_REVIEW_SECRET`). Treat git-exposed secrets as permanently compromised.
  2. Untrack `backend/.env` (`git rm --cached backend/.env`).
  3. Purge `backend/.env` from **all git history and refs** using `git filter-repo --path backend/.env --invert-paths`, force-push (coordinate with collaborators), and contact GitHub support to purge cached views/PRs if public.
  4. Add `gitleaks` or `trufflehog` to `.github/workflows/tests.yml` and pre-commit hooks.

### SEC-02 [CRITICAL] — Path Traversal / Arbitrary `.json` File Write via `rule_id`
- **Locations:** `backend/app/guardrails/rules.py:65` (`validate_rule`), `rules.py:289` (`save_rule`), `backend/app/routes/guardrails.py:390` (`adopt_rule`), `guardrails.py:358,364` (`draft_rule`/`save_draft_rule`).
- **Root cause:** `validate_rule()` checks only `bool(rule.get("rule_id"))` — no regex allowlist. `save_rule()` builds `directory / f"{rule['rule_id']}.v{rule['version']}.json"` with no containment check (`resolve().is_relative_to(...)`). In Python, a `rule_id` starting with `../` escapes `directory`, and starting with `/` replaces `directory` entirely.
- **Reproduced evidence (isolated temp dir):**
  ```text
  validate_rule problems for rule_id='../ESCAPED': []
  save_rule wrote to: /tmp/.../rules/../ESCAPED.v1.json (exists=True, escaped_dir=True)
  ```
- **Impact:** Unauthenticated remote attacker can write/create arbitrary `.json` files anywhere the backend process has write permissions (including modifying repo config/files if writable).
- **Remediation:**
  1. Enforce `FILENAME_RE`-compatible strict regex (`^[a-z0-9][a-z0-9-]{0,63}$`) on `rule_id` in `validate_rule()` and Pydantic request models (`DraftRequest`, `AdoptRequest`).
  2. Verify `resolved = (directory / filename).resolve()` satisfies `resolved.is_relative_to(directory.resolve())` inside `save_rule()`.
  3. Require authentication/authorization on `/api/guardrails/rules/adopt` and `/drafts`.

### SEC-03 [CRITICAL] — Missing Authentication & Authorization on APIs and WebSocket
- **Locations:**
  - Unauthenticated mutating/sensitive routes: `incidents.py` (all CRUD + `DELETE`), `events.py` (text/image/analysis), `postmortems.py` (generate/get/export), `predictions.py` (all), `demo.py` (all), `experiences.py` (all CRUD, import/export, draft-rule, advisor context & feedback, exercises), `guardrails.py` (`draft`, `drafts`, `adopt`, `extract`, `evaluate`, `notifications/preferences`, `notifications/preferences/test`), `hindsight.py` (`status`, `retain`, `recall`, `reflect`).
  - Unauthenticated WebSocket: `backend/app/routes/websocket.py:7` — accepts any client ID and allows subscribing to any `incident_id` UUID with no token or Origin verification.
  - Note: Only `PUT /api/experiences/{id}/review` (checks `EXPERIENCE_REVIEW_SECRET`) and `POST /api/guardrails/notifications/ingest` (checks `NOTIFICATION_SECRET`) enforce secrets using `hmac.compare_digest`.
- **Impact:** Full unauthenticated read/write/delete takeover, cross-incident eavesdropping, memory poisoning, rule tampering, and billing abuse if exposed beyond localhost.
- **Remediation:** Introduce FastAPI auth dependency (e.g., JWT/OIDC or API key for single-team OSS mode, failing closed unless explicit `DEV_ALLOW_ANONYMOUS=true` is set for local dev), enforce workspace/tenant checks on DB queries, and authenticate WebSocket handshakes (short-lived ticket/token + Origin validation).

### SEC-04 [CRITICAL] — Broken or Missing Supabase RLS Policies
- **Locations:**
  - `backend/migrations/001_initial_schema.sql:124-131` (`incidents`, `events`, `post_mortems`): `CREATE POLICY "Allow all for service role" ... FOR ALL USING (true);` **omits `TO service_role`**, so PostgreSQL grants full `SELECT/INSERT/UPDATE/DELETE` to `PUBLIC` (`anon` and `authenticated`).
  - `backend/migrations/002_predictions_table.sql:23-24` (`predictions`): same missing `TO service_role` defect.
  - `backend/migrations/005_notifications.sql`: **RLS not enabled** on `notification_preferences`, `notification_events`, `notification_deliveries`, `notification_pr_revisions`.
  - `backend/migrations/006_experiences.sql`: **RLS not enabled** on `experiences`, `imported_experiences`.
- **Impact:** Combined with the leaked `SUPABASE_URL` + `SUPABASE_KEY` (`anon` JWT) from SEC-01, anyone can read/wipe/poison all incident timelines, post-mortems, predictions, notification settings, and experience library records directly through Supabase PostgREST.
- **Remediation:** Add a new migration `010_lockdown_rls.sql` mirroring the strong pattern already used in `009_experience_advisor.sql`: enable RLS on all tables, drop the overly broad policies, `REVOKE ALL ... FROM anon, authenticated`, and `GRANT ALL ... TO service_role` (using `SUPABASE_SERVICE_KEY` strictly on the backend).

### SEC-05 [HIGH] — Cross-Service / Cross-Environment Memory Leakage in Hindsight
- **Locations:** `backend/app/services/hindsight_service.py:271,299-301,334`; `backend/app/services/event_pipeline.py:224`.
- **Details:** `Hindsight.arecall` and `areflect` default to `tags_match="any"` (verified in `hindsight-client==1.3.2`). Passing `tags=["service:X", "env:Y"]` matches memories with *either* tag. Local fallback has a no-op `pass` on tag mismatch (reproduced). `event_pipeline._recall_from_hindsight()` omits `service` and `env` entirely.
- **Impact:** Incident memories, internal hostnames, or lessons from one service/environment leak into another.
- **Remediation:** Pass explicit `tags_match="all_strict"`, thread incident `service`/`environment` from `experience_incident_contexts` into Hindsight retain/recall/reflect calls, and enforce tag filtering in local fallback.

### SEC-06 [HIGH] — Unredacted Text Sent to External AI & Memory Providers
- **Locations:** `backend/app/services/event_pipeline.py:44,211`; `backend/app/routes/hindsight.py:39`.
- **Details:** Manual text, Slack messages, and direct `/api/hindsight/retain` calls bypass `PrivacyPipeline.redact_text()` before reaching Gemini, Supabase, and Hindsight. (Note: `article.md` falsely states only sanitized text reaches `EventPipeline` and Hindsight.) Also, `presidio-analyzer` and `presidio-anonymizer` are not installed in `backend/.venv`, so PII detection relies on minimal email/IPv4 regex.
- **Remediation:** Run deterministic credential redaction (and Presidio when installed) as a mandatory pre-persistence/pre-LLM/pre-Hindsight gate across all ingestion endpoints, with an explicit opt-out audit log if needed.

### SEC-07 [HIGH] — Unbounded Image Upload (`image.read()`)
- **Location:** `backend/app/routes/events.py:102`.
- **Details:** `image_data = await image.read()` loads the entire upload into RAM with no size cap, content-type check, or magic-byte verification. PIL decompression bombs (`MAX_IMAGE_PIXELS` default is ~89MP) can also cause CPU/RAM exhaustion during OCR.
- **Remediation:** Enforce streaming size cap (e.g., 5–10 MB), verify PNG/JPEG magic bytes, set stricter `Image.MAX_IMAGE_PIXELS`, and return HTTP 413/415 on violation.

### SEC-08 [HIGH] — Incident Content Passed in URL Query Parameters
- **Locations:** `backend/app/routes/events.py:59-64`; `frontend/src/services/api.js:21-24`; `agents/screen-capture/capture.py:103`.
- **Details:** `POST /api/events/text` reads `content` from query strings, logging potentially sensitive incident details in reverse proxies, load balancers, uvicorn access logs, and browser history.
- **Remediation:** Change `POST /api/events/text` to accept a validated JSON body (`BaseModel`). Update `api.js` and `capture.py` (keep brief deprecation shim only if needed).

### SEC-09 [HIGH] — Unauthenticated Notification Config Overwrite & Slack Spam
- **Location:** `backend/app/routes/guardrails.py:665-695`.
- **Details:** Both `POST /api/guardrails/notifications/preferences` and `POST /api/guardrails/notifications/preferences/test` skip `X-Notification-Secret` checking. Anyone can redirect notifications to arbitrary channels or repeatedly send outbound Slack messages.
- **Remediation:** Protect both endpoints with admin auth (or constant-time secret check) and rate-limit test sends.

### SEC-10 [MEDIUM] — Missing `.dockerignore` and Root Container User
- **Locations:** `backend/Dockerfile`, `frontend/Dockerfile`.
- **Details:** `backend/Dockerfile` runs `COPY . .` with no `.dockerignore`, risking baking local `backend/.env` and `.venv` into built images. Neither container drops privileges to a non-root `USER`. `frontend/Dockerfile` uses `npm install` instead of `npm ci`.
- **Remediation:** Add `.dockerignore` excluding `.env`, `.venv`, `__pycache__`, `node_modules`, `test-results`; add non-root `USER` and `HEALTHCHECK`; switch frontend to `npm ci`.

### SEC-11 [MEDIUM] — Secret Passed via CLI Flag & Unchecked HTTP URL
- **Locations:** `.github/workflows/guardrail.yml:91`; `tools/dejavu_guardrail.py:489,553`.
- **Details:** `--secret "$NOTIFICATION_SECRET"` exposes the secret to process listings (`/proc/<pid>/cmdline`). `_run_notify()` also accepts plain `http://` `--app-url`, sending `X-Notification-Secret` in cleartext.
- **Remediation:** Read `NOTIFICATION_SECRET` exclusively from `os.environ`, and refuse non-`https://` URLs except loopback (`127.0.0.1`/`localhost`) when `--allow-insecure-local` is set.

### SEC-12 [MEDIUM] — Missing Security Headers & Body Cap in Nginx
- **Location:** `frontend/nginx.conf`.
- **Details:** No `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, or `client_max_body_size`.
- **Remediation:** Add baseline security headers and `client_max_body_size 10m;`.

### SEC-13 [MEDIUM] — Unauthenticated AI / Compute Cost Abuse
- **Locations:** `routes/demo.py` (`/seed`, `/seed-warnings`, `/replay`, `/dejavu-scenario`), `routes/predictions.py:44`, `routes/hindsight.py:63`, `routes/postmortems.py:17`.
- **Details:** Publicly reachable endpoints trigger unbounded Gemini, embedding, and Hindsight `areflect` calls plus DB writes and background tasks.
- **Remediation:** Gate behind auth, add rate limiting (e.g., `slowapi`), and disable `/api/demo/*` unless `ENABLE_DEMO_ROUTES=true`.

### SEC-14 [MEDIUM] — Raw Exception Details Returned to Clients
- **Locations:** `routes/events.py:153`, `routes/experiences.py:187`, `routes/incidents.py:104`, `routes/postmortems.py:27`, `routes/predictions.py:59`.
- **Remediation:** Log full stack trace server-side with a request correlation ID; return sanitized generic error messages to clients.

### SEC-15 [MEDIUM] — Keystroke Capture Mode Privacy/Performance Hazard
- **Location:** `backend/app/services/screen_capture.py:92-128`.
- **Details:** `KeystrokeTriggeredCapture` triggers a full-screen screenshot on every single printable keystroke (and crashes on Python 3.12 due to `asyncio.get_event_loop()` inside pynput thread).
- **Remediation:** Remove keystroke-triggered full-screen capture entirely, or replace with explicit hotkey/interval capture with clear visual indicator and debounce.

### SEC-16 [LOW] — Permissive CORS Configuration
- **Location:** `backend/app/main.py:130-136`.
- **Details:** `allow_credentials=True` paired with `allow_methods=["*"]` and `allow_headers=["*"]`.
- **Remediation:** Restrict to required methods (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`) and explicit headers (`Content-Type`, `Authorization`, `X-Experience-Review-Key`, `X-Notification-Secret`).

### SEC-17 [LOW] — Internal Git Remote & SHA Exposure
- **Location:** `backend/app/routes/guardrails.py:540-544`.
- **Remediation:** Strip credentials if ever present in remote URL, and require auth on `/api/guardrails/integration`.

### SEC-18 [LOW] — Binary Media Hygiene (Manual Verification Required)
- **Locations:** `docs/screenshots/*.png` (8 files), `dejavu_ops_pitch.mp4`, `dejavu_ops_pitch.pptx`.
- **Note:** Automated text secret scanning does not cover pixels or slide XML. Visually verify no tokens, private repo URLs, or personal data appear before public release.

---

## Positive Security Controls Observed

To maintain objectivity, the following controls are implemented properly:
- **YAML deserialization safety:** `backend/app/guardrails/manifest.py:44-63` subclasses `yaml.SafeLoader` and rejects duplicate keys and Helm templates.
- **Constant-time secret comparisons:** `routes/experiences.py:133` and `routes/guardrails.py:661` use `hmac.compare_digest`.
- **Strong RLS on advisor tables:** `backend/migrations/009_experience_advisor.sql` enables RLS, revokes `anon`/`authenticated`, and grants only `service_role`.
- **Fail-closed credential redaction:** `privacy_pipeline.py:249-253` re-runs credential regexes after redaction and raises `RedactionError` if anything remains.
- **No XSS/eval sinks in frontend:** Zero occurrences of `dangerouslySetInnerHTML`, `innerHTML`, `eval()`, `new Function()`, or secret storage in `localStorage`/`sessionStorage`.
- **Trusted-base CI design:** `.github/workflows/guardrail.yml` archives checker and rules from `origin/<base_ref>`, preventing PRs from weakening the rules checking them.

---

## False-Positive Notes

- `backend/tests/{test_experience_library,test_incident_quality,test_notification_durability,test_notifications,test_screen_privacy}.py` and `tmp/check.py` contain synthetic credential-shaped strings used to test redaction logic. (Confirm none are real keys; replace with clearly marked fake generators if adding `gitleaks` CI rules.)
- `backend/.env.example:9` matched the Slack regex on the placeholder `REDACTED_ROTATE_WITH_PROVIDER` (len=25).
