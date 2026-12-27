# Credential Rotation & Revocation Guide

> **CRITICAL:** Removing `backend/.env` from Git tracking does **NOT** make previously committed credentials safe. Every credential listed below was exposed in reachable Git history (`c207a65`, `71e9eef`, `87771e9`, and partially `64c9a2e`/`2457bc7` on `origin/main`). Treat **all** of them as permanently compromised and rotate/revoke them immediately.

**No secret values are printed in this document.**

---

## Credentials Requiring Manual Rotation / Revocation

| # | Credential / Env Var | Where Exposed (Git Commits) | Shape / Privilege | Risk Level | Action Required |
| ---: | --- | --- | --- | --- | --- |
| 1 | `SUPABASE_SERVICE_KEY` (legacy JWT) | `71e9eef`, `87771e9` (`HEAD`), local `backend/.env` | JWT (`role=service_role`, `exp=2113179820`, len=219) | **CRITICAL** | Bypasses all RLS. Reset/regenerate JWT secret in Supabase Dashboard → Project Settings → API. |
| 2 | `SUPABASE_SERVICE_KEY` (`sb_secret_*`) | `c207a65` | Supabase secret key (len=41) | **CRITICAL** | Revoke this key in Supabase Dashboard → Project Settings → API Keys. |
| 3 | `SUPABASE_KEY` (legacy anon JWT) | `71e9eef`, `87771e9` (`HEAD`), local `backend/.env` | JWT (`role=anon`, `exp=2113179820`, len=208) | **HIGH** | Rotated automatically when you reset the Supabase JWT secret. Also apply migration `010_security_rls_hardening.sql`. |
| 4 | `SUPABASE_KEY` (`sb_publishable_*`) | `c207a65` | Supabase publishable key (len=46) | **MEDIUM** | Revoke/rotate in Supabase Dashboard → Project Settings → API Keys. |
| 5 | `SUPABASE_URL` | `c207a65`, `71e9eef`, `87771e9` (`HEAD`), local `backend/.env` | Project URL (`*.supabase.co`, len=40) | **LOW** | Cannot be changed for existing project; becomes non-sensitive once keys are rotated and migration `010` locks down RLS. |
| 6 | `GEMINI_API_KEY` | `c207a65`, `71e9eef`, `87771e9` (`HEAD`), local `backend/.env` | `AQ.`-prefix API key (len=53) | **HIGH** | Revoke in Google AI Studio / Google Cloud Console → APIs & Services → Credentials. Check billing/quota logs for unauthorized usage. |
| 7 | `HINDSIGHT_API_KEY` | `c207a65`, `71e9eef`, `87771e9` (`HEAD`), local `backend/.env` | API key (len=53) | **HIGH** | Revoke/regenerate in Hindsight dashboard (`hindsight.ai`). Inspect memory bank `dejavu-ops` for unexpected entries. |
| 8 | `NOTIFICATION_SECRET` | `71e9eef`, `87771e9` (`HEAD`), `64c9a2e`, `2457bc7` (`origin/main`), local `backend/.env` | 32-char hex shared secret | **HIGH** | Generate new 32-byte random hex; update the backend and any separately trusted notifier; remove unnecessary GitHub Actions copies. |
| 9 | `EXPERIENCE_REVIEW_SECRET` | `71e9eef`, `87771e9` (`HEAD`), `64c9a2e`, `2457bc7` (`origin/main`), local `backend/.env` | 32-char hex shared secret | **HIGH** | Generate new 32-byte random hex; update backend env only (never frontend `VITE_*`). |

### New Required Secrets (Introduced in Phase 0 Hardening)

Generate distinct cryptographically random values in an approved password manager or secret store. Do not print them to logs or paste them into Git.

| Variable | Purpose | Where Set |
| --- | --- | --- |
| `API_ACCESS_TOKEN` | Workspace/operator REST API & WebSocket authentication | Backend env only (fail-closed HTTP 503 if unset) |
| `ADMIN_API_TOKEN` | Rule adoption, notification prefs/test, incident delete, direct Hindsight retain, lesson delete | Backend env only (fail-closed HTTP 503 if unset) |
| `ENABLE_DEMO_ROUTES` | Enables `/api/demo/*` mutation routes | Keep `false` outside isolated local demos |

---

## Step-by-Step Rotation Order

1. **Supabase** (highest blast radius):
   - Check Supabase logs / Auth / Postgres audit logs for unexpected queries or writes since `c207a65` was pushed.
   - Rotate **both** the legacy JWT secret (invalidates old `anon` + `service_role` JWTs) and revoke the `sb_secret_*` / `sb_publishable_*` API keys from `c207a65`.
   - Review and apply `backend/migrations/010_security_rls_hardening.sql` to lock down tables, views, and RPC functions.
   - Update `backend/.env` (local) and deployment host env vars (e.g., Railway) with the new `SUPABASE_SERVICE_KEY` (backend only).
2. **Google / Gemini API Key**:
   - Delete/revoke the old `AQ.` key in Google Cloud / AI Studio.
   - Create a replacement restricted to the Gemini API (and IP/quota limits).
   - Check billing/usage dashboards for anomalies.
3. **Hindsight API Key**:
   - Revoke the exposed key in Hindsight Cloud.
   - Create a replacement key scoped strictly to the `dejavu-ops` bank if supported.
   - Inspect bank contents for unauthorized memories.
4. **Application Secrets**:
   - Regenerate `NOTIFICATION_SECRET`, `EXPERIENCE_REVIEW_SECRET`, `API_ACCESS_TOKEN`, and `ADMIN_API_TOKEN` (four distinct random values).
   - Update the backend and any trusted notification sender. The PR workflow no longer needs this secret: remove stale GitHub copies unless a separate trusted job requires one.
5. **Slack Credentials**:
   - Local/history scan confirmed `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, and `SLACK_SIGNING_SECRET` are 25-char placeholders. If any real Slack tokens were ever pasted locally outside git, rotate them in Slack App Settings.
6. **Verify After Rotation**:
   - Confirm old keys return HTTP `401`/`403` against their providers. *(Do not test exposed keys automatically; verify revocation in each provider's dashboard.)*
   - Run the Git history rewrite procedure in [GIT_HISTORY_CLEANUP_GUIDE.md](GIT_HISTORY_CLEANUP_GUIDE.md) after rotating keys.

---

## Post-Rotation Monitoring Checklist

- [ ] Supabase JWT secret rotated and old `sb_secret_*` / `sb_publishable_*` keys revoked
- [ ] Supabase query/auth logs reviewed for unauthorized access
- [ ] `GEMINI_API_KEY` revoked and billing usage reviewed
- [ ] `HINDSIGHT_API_KEY` revoked and memory bank reviewed
- [ ] `NOTIFICATION_SECRET` rotated in the backend and trusted senders; stale CI copies removed
- [ ] `EXPERIENCE_REVIEW_SECRET`, `API_ACCESS_TOKEN`, `ADMIN_API_TOKEN` set to distinct values
- [ ] Local `backend/.env` updated (never staged/committed)
