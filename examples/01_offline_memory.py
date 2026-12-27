"""Example 1: Offline incident registration, scoped retrieval, and JSON export."""

from dejavu_ops import DejaVuClient

client = DejaVuClient()  # credential-free, in-memory offline mode

client.register_incident({
    "incident_id": "inc-demo-1",
    "title": "Checkout DB pool exhaustion during rollout",
    "service": "checkout-api",
    "environment": "prod",
    "symptoms": ["HTTP 504", "connection pool exhausted"],
    "error_signatures": ["http_504", "connection_pool_exhausted", "db_pool_size"],
    "technology_tags": ["postgresql", "kubernetes"],
    "verified_root_cause": "17 surge pods x DB_POOL_SIZE=15 exceeded 160 reserved connections",
    "remediation_actions": [
        {"action": "Lower DB_POOL_SIZE from 15 to 9", "status": "succeeded", "verified": True}
    ],
    "recovery_outcome": "Error rate returned to 0.2%",
    "evidence_references": [
        {"ref_id": "ev-1", "kind": "yaml", "summary": "17 x 15 = 255 > 160", "verified": True}
    ],
    "verified_allocation": 160,
    "verified_allocation_source": "capacity review 2026-03-10",
    "verification_status": "synthetic",
    "provenance": {"source_system": "example", "is_synthetic": True},
})

result = client.retrieve({
    "service": "checkout-api",
    "environment": "prod",
    "query_text": "HTTP 504 connection pool exhausted DB_POOL_SIZE=15",
    "error_signatures": ["http_504", "connection_pool_exhausted"],
})

print(client.export_json({
    "abstained": result.abstained,
    "mode": result.retrieval_mode,
    "matches": [r.model_dump(mode="json") for r in result.recommendations],
}))
