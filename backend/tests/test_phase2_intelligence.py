"""Phase 2 tests: AI provider abstraction, memory schema, adaptive retrieval,
bounded feedback ranking, prevention gate, API endpoints, and eval outputs.

Zero external inference calls, zero network access, zero fabricated metrics.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings
from app.guardrails.prevention import PreventionProposalError, propose_guardrail_from_memory
from app.models.incident_memory import (
    EvidenceReference,
    IncidentMemoryRecord,
    IncidentProvenance,
    RemediationRecord,
    RemediationStatus,
    RetrievalQuery,
    VerificationStatus,
)
from app.routes import intelligence as intel_routes
from app.services.adaptive_retrieval import (
    FEEDBACK_MAX_ADJUSTMENT,
    FEEDBACK_MIN_ADJUSTMENT,
    AdaptiveRetriever,
    FeedbackLedger,
)
from app.services.ai_provider import (
    GeminiGenAIProvider,
    OfflineDeterministicProvider,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


def _record(
    incident_id: str,
    title: str,
    service: str = "checkout-api",
    environment: str = "prod",
    symptoms=None,
    sigs=None,
    tags=None,
    verified_root_cause: str | None = "Pool exceeded allocation",
    hypotheses=None,
    remediations=None,
    evidence=None,
    verified_allocation: int | None = None,
    verified_allocation_source: str | None = None,
    status: VerificationStatus = VerificationStatus.VERIFIED,
    embedding=None,
    embedding_model=None,
    embedding_is_semantic: bool = False,
) -> IncidentMemoryRecord:
    return IncidentMemoryRecord(
        incident_id=incident_id,
        title=title,
        service=service,
        environment=environment,
        symptoms=symptoms or ["HTTP 504", "connection pool exhausted"],
        error_signatures=sigs or ["http_504", "connection_pool_exhausted"],
        technology_tags=tags or ["postgresql", "kubernetes"],
        verified_root_cause=verified_root_cause,
        model_hypotheses=hypotheses or [],
        remediation_actions=remediations or [
            RemediationRecord(action="Lower DB_POOL_SIZE to 9", status=RemediationStatus.SUCCEEDED, outcome_summary="Recovered", verified=True)
        ],
        recovery_outcome="504s cleared",
        evidence_references=evidence if evidence is not None else [
            EvidenceReference(ref_id=f"ev-{incident_id}", kind="yaml", summary="17 x 15 = 255 > 160", verified=True)
        ],
        verified_allocation=verified_allocation,
        verified_allocation_source=verified_allocation_source,
        occurred_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        resolved_at=datetime(2026, 12, 1, 1, tzinfo=timezone.utc),
        provenance=IncidentProvenance(source_system="test", is_synthetic=True),
        verification_status=status,
        embedding=embedding,
        embedding_model=embedding_model,
        embedding_is_semantic=embedding_is_semantic,
    )


# ── AI Provider Abstraction ─────────────────────────────────────────────────


def test_no_deprecated_google_generativeai_imported():
    assert "google.generativeai" not in sys.modules


def test_offline_provider_behavior():
    prov = OfflineDeterministicProvider()
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(prov.complete_text("test"))
    vec, mode = asyncio.run(prov.embed_text("pool exhausted", dimension=768))
    assert len(vec) == 768
    assert "lexical" in mode.lower()


def test_gemini_provider_timeout_handling(monkeypatch):
    import time

    def slow_generate(**kwargs):
        time.sleep(0.3)
        return SimpleNamespace(text="late")

    prov = GeminiGenAIProvider(api_key="synthetic-key", model="gemini-3.5-flash-lite", embedding_model="gemini-embedding-001")
    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=slow_generate))
    monkeypatch.setattr(prov, "_get_client", lambda: fake_client)

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(prov.complete_text("hello", timeout_seconds=0.05))


# ── Memory Schema ───────────────────────────────────────────────────────────


def test_memory_schema_separates_facts_from_hypotheses():
    rec = _record(
        "inc-h",
        "Unverified hypothesis incident",
        verified_root_cause=None,
        hypotheses=["Maybe a network flap"],
        evidence=[],
        status=VerificationStatus.HYPOTHESIS,
    )
    assert rec.verified_root_cause is None
    assert rec.model_hypotheses == ["Maybe a network flap"]
    assert rec.evidence_availability() == "missing"
    assert not rec.has_verified_evidence()


# ── Adaptive Retrieval & Cross-Environment Isolation ────────────────────────


def test_strict_scope_isolation_and_abstention():
    corpus = [
        _record("p-prod", "Checkout prod pool exhaustion", service="checkout-api", environment="prod"),
        _record("p-stage", "Checkout staging pool exhaustion", service="checkout-api", environment="staging"),
        _record("p-billing", "Billing prod pool exhaustion", service="billing-api", environment="prod"),
    ]
    retriever = AdaptiveRetriever()

    res_prod = retriever.retrieve(
        RetrievalQuery(
            service="checkout-api",
            environment="prod",
            query_text="connection pool exhausted HTTP 504",
            error_signatures=["http_504", "connection_pool_exhausted"],
        ),
        corpus,
    )
    assert [r.incident_id for r in res_prod.recommendations] == ["p-prod"]
    assert res_prod.candidates_excluded_scope == 2

    # Novel query abstains cleanly
    novel = retriever.retrieve(
        RetrievalQuery(
            service="checkout-api",
            environment="prod",
            query_text="GraphQL federation schema deprecation warning",
            technology_tags=["graphql"],
        ),
        corpus,
    )
    assert novel.abstained is True
    assert novel.recommendations == []


def test_recommendations_carry_evidence_and_no_fake_confidence_percentage():
    corpus = [_record("inc-1", "Checkout DB pool saturation", verified_allocation=160, verified_allocation_source="review 2026")]
    res = AdaptiveRetriever().retrieve(
        RetrievalQuery(
            service="checkout-api",
            environment="prod",
            query_text="HTTP 504 connection pool exhausted",
            error_signatures=["http_504", "connection_pool_exhausted"],
        ),
        corpus,
    )
    rec = res.recommendations[0]
    assert rec.advisory_only is True
    assert rec.requires_human_approval is True
    assert rec.supporting_incidents
    assert rec.retrieval_reasons
    assert rec.verification_steps
    assert rec.uncertainty_notes  # notes offline deterministic & synthetic
    assert "confidence" not in rec.model_dump()


# ── Bounded, Duplicate-Safe, Reversible Feedback Ranking ────────────────────


def test_feedback_shifts_ranking_is_bounded_duplicate_safe_and_reversible():
    c1 = _record("inc-a", "Pool exhaustion A", verified_root_cause="A cause")
    c2 = _record("inc-b", "Pool exhaustion B", verified_root_cause="B cause")
    # Make c1 slightly higher initially via succeeded remediation, c2 unverified
    c2.remediation_actions = [RemediationRecord(action="Check pool", status=RemediationStatus.UNVERIFIED)]

    q = RetrievalQuery(
        service="checkout-api", environment="prod",
        query_text="HTTP 504 connection pool exhausted",
        error_signatures=["http_504", "connection_pool_exhausted"],
    )
    ledger = FeedbackLedger()
    retriever = AdaptiveRetriever(ledger)

    before = [r.incident_id for r in retriever.retrieve(q, [c1, c2]).recommendations]
    assert before == ["inc-a", "inc-b"]

    # Duplicate votes from same actor must NOT stack
    fb1, dup1 = ledger.record(incident_id="inc-a", actor_id="sre1", service="checkout-api", environment="prod", vote="irrelevant", action_outcome="failed")
    _, dup2 = ledger.record(incident_id="inc-a", actor_id="sre1", service="checkout-api", environment="prod", vote="irrelevant", action_outcome="failed")
    assert dup1 is False and dup2 is True
    fb2, _ = ledger.record(incident_id="inc-b", actor_id="sre1", service="checkout-api", environment="prod", vote="useful", action_outcome="succeeded")

    after = [r.incident_id for r in retriever.retrieve(q, [c1, c2]).recommendations]
    assert after == ["inc-b", "inc-a"]

    # Bounds enforcement with many actors
    for i in range(10):
        ledger.record(incident_id="inc-b", actor_id=f"actor-{i}", service="checkout-api", environment="prod", vote="useful", action_outcome="succeeded")
    adj, _ = ledger.adjustment_for("inc-b", "checkout-api", "prod")
    assert adj == FEEDBACK_MAX_ADJUSTMENT
    neg_adj, _ = ledger.adjustment_for("inc-a", "checkout-api", "prod")
    assert neg_adj >= FEEDBACK_MIN_ADJUSTMENT

    # Feedback cannot bypass abstention for an unrelated query
    novel = retriever.retrieve(
        RetrievalQuery(service="checkout-api", environment="prod", query_text="totally unrelated font kerning"),
        [c1, c2],
    )
    assert novel.abstained is True

    # Feedback in prod never affects staging
    assert ledger.adjustment_for("inc-b", "checkout-api", "staging") == (0.0, 0)

    # Revert restores exact original order
    assert ledger.revert(fb1.feedback_id) is True
    assert ledger.revert(fb2.feedback_id) is True
    for entry in ledger.all_entries():
        ledger.revert(entry.feedback_id)
    reverted = [r.incident_id for r in retriever.retrieve(q, [c1, c2]).recommendations]
    assert reverted == before


# ── Evidence-Backed Guardrail Prevention Gate ───────────────────────────────


def test_prevention_gate_rejects_unverified_and_unsupported_thresholds():
    unverified = _record("u1", "Unverified", status=VerificationStatus.UNVERIFIED)
    with pytest.raises(PreventionProposalError, match="unverified"):
        propose_guardrail_from_memory(
            unverified, rule_id="checkout-pool", version=1,
            manifests=["deploy/prod/checkout-api/deployment.yaml"],
            proposed_allocation=160, allocation_source="review",
        )

    no_source = _record("v1", "Verified no alloc", status=VerificationStatus.VERIFIED)
    with pytest.raises(PreventionProposalError, match="allocation_source"):
        propose_guardrail_from_memory(
            no_source, rule_id="checkout-pool", version=1,
            manifests=["deploy/prod/checkout-api/deployment.yaml"],
            proposed_allocation=160,
        )

    valid = _record(
        "v2", "Verified with alloc", status=VerificationStatus.VERIFIED,
        verified_allocation=160, verified_allocation_source="capacity review 2026-03-10",
    )
    proposal = propose_guardrail_from_memory(
        valid, rule_id="checkout-pool", version=2, previous_version=1,
        manifests=["deploy/prod/checkout-api/deployment.yaml"],
        requested_by="sre-lead",
    )
    assert proposal["draft_rule"]["status"] == "draft"
    assert proposal["audit"]["requires_human_review"] is True
    assert proposal["audit"]["auto_deploy"] is False
    assert "rollback" in proposal["audit"]["rollback_command"].lower() or "git revert" in proposal["audit"]["rollback_command"]


# ── Intelligence API Routes & Auth ──────────────────────────────────────────


def test_intelligence_api_routes_enforce_auth(monkeypatch):
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "intel-api")
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "intel-admin")
    monkeypatch.setattr(settings, "OPERATOR_MEMORY_SCOPES", ["checkout-api/prod"])

    app = FastAPI()
    app.include_router(intel_routes.router)
    with TestClient(app) as client:
        assert client.get("/api/intelligence/memory?service=a&environment=b").status_code == 401
        api_h = {"Authorization": "Bearer intel-api"}
        rec = _record("api-inc-1", "Checkout API pool saturation", verified_allocation=160, verified_allocation_source="cap review")
        assert client.post("/api/intelligence/memory", json=rec.model_dump(mode="json"), headers=api_h).status_code == 403
        saved = client.post("/api/intelligence/memory", json=rec.model_dump(mode="json"),
                            headers={**api_h, "X-Admin-Token": "intel-admin"})
        assert saved.status_code == 200
        assert saved.json()["verification_status"] == "unverified"
        assert saved.json()["verified_allocation"] is None
        assert not any(item["verified"] for item in saved.json()["evidence_references"])
        assert client.get("/api/intelligence/memory?service=checkout-api&environment=staging", headers=api_h).status_code == 403

        ret = client.post("/api/intelligence/retrieve", json={
            "service": "checkout-api", "environment": "prod",
            "query_text": "HTTP 504 connection pool exhausted",
            "error_signatures": ["http_504", "connection_pool_exhausted"],
        }, headers=api_h)
        assert ret.status_code == 200
        assert ret.json()["recommendations"][0]["verification_status"] == "unverified"

        fb = client.post("/api/intelligence/feedback", json={
            "incident_id": "api-inc-1",
            "service": "checkout-api", "environment": "prod",
            "vote": "useful",
        }, headers=api_h)
        assert fb.status_code == 200
        fb_id = fb.json()["feedback_id"]

        # Reverting feedback requires ADMIN token
        assert client.post(f"/api/intelligence/feedback/{fb_id}/revert", headers=api_h).status_code == 403
        assert client.post(f"/api/intelligence/feedback/{fb_id}/revert", headers={**api_h, "X-Admin-Token": "intel-admin"}).status_code == 200


# ── Evaluation Harness Outputs Exist & Show 0% Leakage ──────────────────────


def test_eval_outputs_valid_and_zero_leakage():
    res_path = ROOT / "evals/results/eval_results.json"
    csv_path = ROOT / "evals/results/eval_results.csv"
    assert res_path.is_file() and csv_path.is_file()
    data = json.loads(res_path.read_text(encoding="utf-8"))
    for split in ("development", "held_out"):
        adap = data["splits"][split]["adaptive_offline"]
        assert adap["cross_env_leakage_count"] == 0
        assert adap["cross_service_leakage_count"] == 0
    assert data["feedback_rank_shift_test"]["ranking_shifted"] is True
    assert data["feedback_rank_shift_test"]["revert_restored_exact_order"] is True
