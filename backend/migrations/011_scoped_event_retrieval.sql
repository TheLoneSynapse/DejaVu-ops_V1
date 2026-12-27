BEGIN;

-- Old events without a trusted, enabled incident context are ineligible.
CREATE FUNCTION public.search_scoped_similar_events(
    source_incident UUID, query_embedding vector(768), match_threshold float,
    match_count int, filter_type text
)
RETURNS TABLE (event_id UUID, incident_id UUID, content text, type text, actor text,
               "timestamp" timestamptz, similarity float)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public, extensions
AS $$
    SELECT e.id, e.incident_id, e.content, e.type, e.actor, e."timestamp",
           1 - (e.embedding <=> query_embedding)
    FROM public.events e
    JOIN public.experience_incident_contexts target ON target.id = e.incident_id
    JOIN public.experience_incident_contexts source ON source.id = source_incident
    WHERE e.incident_id <> source_incident
      AND source.payload->>'enabled' = 'true' AND target.payload->>'enabled' = 'true'
      AND nullif(source.payload->>'service', '') = target.payload->>'service'
      AND nullif(source.payload->>'environment', '') = target.payload->>'environment'
      AND (filter_type IS NULL OR e.type = filter_type)
      AND 1 - (e.embedding <=> query_embedding) > match_threshold
    ORDER BY e.embedding <=> query_embedding
    LIMIT least(greatest(match_count, 0), 100);
$$;

REVOKE EXECUTE ON FUNCTION public.search_scoped_similar_events(UUID, vector, float, int, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.search_scoped_similar_events(UUID, vector, float, int, text) TO service_role;
REVOKE EXECUTE ON FUNCTION public.search_similar_events(vector, float, int, text) FROM PUBLIC, anon, authenticated, service_role;

COMMIT;
