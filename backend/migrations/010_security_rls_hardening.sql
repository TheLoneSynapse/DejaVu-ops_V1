-- Migration 010: Security & RLS Hardening
--
-- Fixes insecure Row Level Security policies and grants introduced in
-- migrations 001, 002, 005, and 006 so that ONLY the backend `service_role`
-- can access DejaVu Ops tables, views, and RPC functions.
--
-- DO NOT run automatically against production without reviewing application
-- configuration: the backend MUST use SUPABASE_SERVICE_KEY (never the anon key
-- and never exposed to frontend VITE_* variables).
--
-- Matches the security posture already established in 009_experience_advisor.sql.

BEGIN;

-- ── 1. Core incident tables (migrations 001 & 002) ──────────────────────────
-- Previous policies omitted `TO service_role`, applying FOR ALL USING (true)
-- to PUBLIC (including `anon` and `authenticated`).

ALTER TABLE IF EXISTS public.incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.post_mortems ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.predictions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Allow all for service role" ON public.incidents;
DROP POLICY IF EXISTS "Allow all for service role" ON public.events;
DROP POLICY IF EXISTS "Allow all for service role" ON public.post_mortems;
DROP POLICY IF EXISTS "Allow all for service role" ON public.predictions;

DROP POLICY IF EXISTS "service_role_all_incidents" ON public.incidents;
DROP POLICY IF EXISTS "service_role_all_events" ON public.events;
DROP POLICY IF EXISTS "service_role_all_post_mortems" ON public.post_mortems;
DROP POLICY IF EXISTS "service_role_all_predictions" ON public.predictions;

CREATE POLICY "service_role_all_incidents" ON public.incidents
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_events" ON public.events
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_post_mortems" ON public.post_mortems
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_predictions" ON public.predictions
    FOR ALL TO service_role USING (true) WITH CHECK (true);

REVOKE ALL ON TABLE
    public.incidents,
    public.events,
    public.post_mortems,
    public.predictions
FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE
    public.incidents,
    public.events,
    public.post_mortems,
    public.predictions
TO service_role;

-- ── 2. Notification tables (migration 005) ──────────────────────────────────
-- Previously had NO RLS enabled at all (world-readable/writable via anon key).

ALTER TABLE IF EXISTS public.notification_preferences ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.notification_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.notification_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.notification_pr_revisions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "service_role_all_notification_preferences" ON public.notification_preferences;
DROP POLICY IF EXISTS "service_role_all_notification_events" ON public.notification_events;
DROP POLICY IF EXISTS "service_role_all_notification_deliveries" ON public.notification_deliveries;
DROP POLICY IF EXISTS "service_role_all_notification_pr_revisions" ON public.notification_pr_revisions;

CREATE POLICY "service_role_all_notification_preferences" ON public.notification_preferences
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_notification_events" ON public.notification_events
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_notification_deliveries" ON public.notification_deliveries
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_notification_pr_revisions" ON public.notification_pr_revisions
    FOR ALL TO service_role USING (true) WITH CHECK (true);

REVOKE ALL ON TABLE
    public.notification_preferences,
    public.notification_events,
    public.notification_deliveries,
    public.notification_pr_revisions
FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE
    public.notification_preferences,
    public.notification_events,
    public.notification_deliveries,
    public.notification_pr_revisions
TO service_role;

-- ── 3. Experience Library tables (migration 006) ────────────────────────────
-- Previously had NO RLS enabled at all.

ALTER TABLE IF EXISTS public.experiences ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.imported_experiences ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "service_role_all_experiences" ON public.experiences;
DROP POLICY IF EXISTS "service_role_all_imported_experiences" ON public.imported_experiences;

CREATE POLICY "service_role_all_experiences" ON public.experiences
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_imported_experiences" ON public.imported_experiences
    FOR ALL TO service_role USING (true) WITH CHECK (true);

REVOKE ALL ON TABLE
    public.experiences,
    public.imported_experiences
FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE
    public.experiences,
    public.imported_experiences
TO service_role;

-- ── 4. Re-assert advisor tables lockdown (migration 009) ────────────────────
ALTER TABLE IF EXISTS public.experience_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.experience_incident_contexts ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.experience_advisories ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "service_role_all_experience_reviews" ON public.experience_reviews;
DROP POLICY IF EXISTS "service_role_all_experience_incident_contexts" ON public.experience_incident_contexts;
DROP POLICY IF EXISTS "service_role_all_experience_advisories" ON public.experience_advisories;

CREATE POLICY "service_role_all_experience_reviews" ON public.experience_reviews
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_experience_incident_contexts" ON public.experience_incident_contexts
    FOR ALL TO service_role USING (true) WITH CHECK (true);

CREATE POLICY "service_role_all_experience_advisories" ON public.experience_advisories
    FOR ALL TO service_role USING (true) WITH CHECK (true);

REVOKE ALL ON TABLE
    public.experience_reviews,
    public.experience_incident_contexts,
    public.experience_advisories
FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE
    public.experience_reviews,
    public.experience_incident_contexts,
    public.experience_advisories
TO service_role;

-- ── 5. Views: ensure caller RLS is enforced (PostgreSQL 15+ / Supabase) ─────
ALTER VIEW IF EXISTS public.active_incidents SET (security_invoker = true);
ALTER VIEW IF EXISTS public.incident_event_count SET (security_invoker = true);
ALTER VIEW IF EXISTS public.prediction_accuracy SET (security_invoker = true);

REVOKE ALL ON TABLE
    public.active_incidents,
    public.incident_event_count,
    public.prediction_accuracy
FROM PUBLIC, anon, authenticated;

GRANT SELECT ON TABLE
    public.active_incidents,
    public.incident_event_count,
    public.prediction_accuracy
TO service_role;

-- ── 6. RPC functions: restrict execution to service_role only ───────────────
REVOKE ALL ON FUNCTION public.search_similar_events(vector(768), float, int, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.search_similar_events(vector(768), float, int, text) TO service_role;

REVOKE ALL ON FUNCTION public.get_incident_timeline(UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_incident_timeline(UUID) TO service_role;

REVOKE ALL ON FUNCTION public.increment_warning_count(UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.increment_warning_count(UUID) TO service_role;

-- ── 7. Data integrity fix: prevent NULL warning_count poisoning ─────────────
UPDATE public.incidents SET warning_count = 0 WHERE warning_count IS NULL;
ALTER TABLE IF EXISTS public.incidents ALTER COLUMN warning_count SET NOT NULL;
ALTER TABLE IF EXISTS public.incidents ALTER COLUMN warning_count SET DEFAULT 0;

-- ── 8. Prevent future default public grants on objects created by postgres ──
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated;

COMMIT;
