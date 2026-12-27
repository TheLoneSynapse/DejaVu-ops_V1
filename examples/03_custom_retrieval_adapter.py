"""Example 3: Custom RetrievalStrategy wrapped by DejaVu's hard scope guard."""

from dejavu_ops import DejaVuClient, EvidenceRecommendation, RetrievalResult


class ExactTitleRetriever:
    name = "exact-title"

    def retrieve(self, query, corpus):
        hits = []
        for rec in corpus:
            if query.query_text.lower() in rec.title.lower():
                hits.append(EvidenceRecommendation(
                    incident_id=rec.incident_id,
                    title=rec.title,
                    service=rec.service,
                    environment=rec.environment,
                    verification_status=rec.verification_status,
                    is_synthetic=rec.provenance.is_synthetic,
                    evidence_availability=rec.evidence_availability(),
                    retrieval_mode="exact-title",
                    score=1.0,
                    score_breakdown={"title_match": 1.0},
                    supporting_incidents=[{"incident_id": rec.incident_id, "title": rec.title}],
                    retrieval_reasons=["Exact substring match in title"],
                    similarities=[],
                    differences=[],
                    uncertainty_notes=["Custom retriever — verify manually."],
                    suggested_remediations=[],
                    verification_steps=[],
                ))
        return RetrievalResult(
            recommendations=hits,
            abstained=not hits,
            abstention_reason="No exact title match" if not hits else None,
            retrieval_mode="exact-title",
            candidates_considered=len(corpus),
            candidates_excluded_scope=0,
            latency_ms=0.0,
        )


client = DejaVuClient()
client.register_incident({
    "incident_id": "t-prod", "title": "Redis eviction spike",
    "service": "checkout-api", "environment": "prod",
    "provenance": {"source_system": "example", "is_synthetic": True},
})
client.register_incident({
    "incident_id": "t-stg", "title": "Redis eviction spike",
    "service": "checkout-api", "environment": "staging",
    "provenance": {"source_system": "example", "is_synthetic": True},
})
client.extensions.register_retriever(ExactTitleRetriever(), reviewed=True)
res = client.retrieve(
    {"service": "checkout-api", "environment": "prod", "query_text": "redis eviction"},
    retriever_name="exact-title",
)
print("Matched (prod only):", [r.incident_id for r in res.recommendations])
