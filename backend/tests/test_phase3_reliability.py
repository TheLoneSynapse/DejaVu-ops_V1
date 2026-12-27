"""Phase 3 tests: durable FeedbackLedger, corruption/write-failure rollback,
concurrency safety, container/Nginx/CI hardening, and eval v2 integrity.
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings
from app.models.incident_memory import (
    EvidenceReference,
    IncidentMemoryRecord,
    IncidentProvenance,
    RemediationRecord,
    RemediationStatus,
    VerificationStatus,
)
from app.routes import intelligence as intel_routes
from app.services.adaptive_retrieval import (
    FEEDBACK_MAX_ADJUSTMENT,
    FeedbackLedger,
    FeedbackStorageError,
)


def test_feedback_ledger_persists_across_restart_and_reverts_durably(tmp_path):
    ledger_path = tmp_path / "feedback_ledger.json"
    l1 = FeedbackLedger(storage_path=ledger_path)
    fb, dup = l1.record(
        incident_id="inc-1", actor_id="sre-a",
        service="checkout-api", environment="prod",
        vote="useful", action_outcome="succeeded",
    )
    assert dup is False
    assert ledger_path.is_file()

    # Duplicate vote after restart is detected
    l2 = FeedbackLedger(storage_path=ledger_path)
    _, dup_after = l2.record(
        incident_id="inc-1", actor_id="sre-a",
        service="checkout-api", environment="prod",
        vote="useful", action_outcome="succeeded",
    )
    assert dup_after is True
    assert l2.adjustment_for("inc-1", "checkout-api", "prod") == (0.2, 1)
    assert l2.adjustment_for("inc-1", "checkout-api", "staging") == (0.0, 0)

    # Revert persists across restart
    assert l2.revert(fb.feedback_id) is True
    l3 = FeedbackLedger(storage_path=ledger_path)
    assert l3.adjustment_for("inc-1", "checkout-api", "prod") == (0.0, 0)


def test_feedback_ledger_corrupted_file_fails_loudly_without_overwrite(tmp_path):
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(FeedbackStorageError, match="Failed to load"):
        FeedbackLedger(storage_path=corrupt)
    assert corrupt.read_text(encoding="utf-8") == "{not valid json"

    bad_schema = tmp_path / "bad_schema.json"
    bad_schema.write_text('{"schema_version": 999, "entries": []}', encoding="utf-8")
    with pytest.raises(FeedbackStorageError, match="Corrupted"):
        FeedbackLedger(storage_path=bad_schema)


def test_feedback_ledger_rolls_back_on_write_failure(tmp_path, monkeypatch):
    path = tmp_path / "fb.json"
    ledger = FeedbackLedger(storage_path=path)

    def boom():
        raise FeedbackStorageError("disk full")

    monkeypatch.setattr(ledger, "_persist_locked", boom)
    with pytest.raises(FeedbackStorageError, match="disk full"):
        ledger.record(
            incident_id="inc-fail", actor_id="sre-1",
            service="checkout-api", environment="prod",
            vote="useful", action_outcome="succeeded",
        )
    # In-memory state was rolled back — never shows unpersisted write!
    assert ledger.all_entries() == []
    assert ledger.adjustment_for("inc-fail", "checkout-api", "prod") == (0.0, 0)


def test_feedback_ledger_concurrent_writes_are_safe_and_bounded(tmp_path):
    path = tmp_path / "concurrent.json"
    ledger = FeedbackLedger(storage_path=path)
    errors = []

    def worker(idx: int):
        try:
            ledger.record(
                incident_id="inc-c", actor_id=f"sre-{idx}",
                service="checkout-api", environment="prod",
                vote="useful", action_outcome="succeeded",
            )
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    reloaded = FeedbackLedger(storage_path=path)
    adj, count = reloaded.adjustment_for("inc-c", "checkout-api", "prod")
    assert count == 12
    assert adj == FEEDBACK_MAX_ADJUSTMENT


def test_intelligence_api_persists_memory_and_feedback_across_restart(tmp_path, monkeypatch):
    mem_path = tmp_path / "mem.json"
    fb_path = tmp_path / "fb.json"
    monkeypatch.setenv("DEJAVU_MEMORY_STORE_PATH", str(mem_path))
    monkeypatch.setenv("DEJAVU_FEEDBACK_LEDGER_PATH", str(fb_path))
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "p3-api")
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "p3-admin")
    monkeypatch.setattr(settings, "OPERATOR_MEMORY_SCOPES", ["checkout-api/prod"])
    monkeypatch.setattr(settings, "EXPERIENCE_REVIEW_SECRET", "p3-review")

    app = FastAPI()
    app.include_router(intel_routes.router)
    headers = {"Authorization": "Bearer p3-api"}
    rec = IncidentMemoryRecord(
        incident_id="p3-inc-1",
        title="Checkout pool surge saturation",
        service="checkout-api",
        environment="prod",
        symptoms=["HTTP 504", "connection pool exhausted"],
        error_signatures=["http_504", "connection_pool_exhausted"],
        technology_tags=["postgresql", "kubernetes"],
        verified_root_cause="17 pods x 15 > 160",
        remediation_actions=[RemediationRecord(action="Lower pool to 9", status=RemediationStatus.SUCCEEDED, verified=True)],
        recovery_outcome="Recovered",
        evidence_references=[EvidenceReference(ref_id="ev-1", kind="yaml", summary="255 > 160", verified=True)],
        verified_allocation=160,
        verified_allocation_source="capacity review",
        occurred_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        resolved_at=datetime(2026, 12, 1, 1, tzinfo=timezone.utc),
        provenance=IncidentProvenance(source_system="offline-e2e", is_synthetic=True),
        verification_status=VerificationStatus.SYNTHETIC,
    )

    with TestClient(app, headers=headers) as client:
        assert client.post("/api/intelligence/memory", json=rec.model_dump(mode="json"),
                           headers={"X-Admin-Token": "p3-admin"}).status_code == 200
        proposal = {"incident_id": rec.incident_id, "rule_id": "checkout-db-pool", "manifests": ["deployment.yaml"]}
        assert client.post("/api/intelligence/propose-guardrail", json=proposal).status_code == 422
        review = {"evidence_ids": ["ev-1"], "root_cause": "17 pods x 15 > 160",
                  "allocation": 160, "allocation_source": "capacity review"}
        assert client.post("/api/intelligence/memory/p3-inc-1/verify", json=review).status_code == 403
        assert client.post("/api/intelligence/memory/p3-inc-1/verify", json=review,
                           headers={"X-Experience-Review-Key": "p3-review"}).status_code == 200
        assert client.post("/api/intelligence/feedback", json={
            "incident_id": rec.incident_id, "service": "checkout-api", "environment": "prod",
            "vote": "useful", "actor_id": "another-operator",
        }).status_code == 422
        fb = client.post("/api/intelligence/feedback", json={
            "incident_id": "p3-inc-1",
            "service": "checkout-api", "environment": "prod",
            "vote": "useful",
        })
        assert fb.status_code == 200
        assert fb.json()["persisted"] is True

    # Each request opens a fresh disk-backed adapter.

    with TestClient(app, headers=headers) as client:
        items = client.get("/api/intelligence/memory?service=checkout-api&environment=prod").json()
        assert len(items) == 1
        ret = client.post("/api/intelligence/retrieve", json={
            "service": "checkout-api", "environment": "prod",
            "query_text": "HTTP 504 connection pool exhausted",
            "error_signatures": ["http_504", "connection_pool_exhausted"],
        }).json()
        assert ret["recommendations"][0]["feedback_vote_count"] == 1
        assert ret["recommendations"][0]["feedback_net_adjustment"] == 0.12
        prop = client.post("/api/intelligence/propose-guardrail", json={
            "incident_id": "p3-inc-1", "rule_id": "checkout-db-pool",
            "version": 1, "manifests": ["deploy/prod/checkout-api/deployment.yaml"],
        }).json()
        assert prop["draft_rule"]["status"] == "draft"
        assert prop["audit"]["requires_human_review"] is True


def test_container_nginx_and_ci_security_configs():
    b_df = (ROOT / "backend/Dockerfile").read_text(encoding="utf-8")
    f_df = (ROOT / "frontend/Dockerfile").read_text(encoding="utf-8")
    compose = (ROOT / "docker/docker-compose.yml").read_text(encoding="utf-8")
    nginx = (ROOT / "frontend/nginx.conf").read_text(encoding="utf-8")
    wf = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")

    assert (ROOT / ".dockerignore").is_file()
    assert (ROOT / "frontend/.dockerignore").is_file()
    assert "USER 10001:10001" in b_df and "HEALTHCHECK" in b_df
    assert "USER 101:101" in f_df and "npm ci" in f_df and "HEALTHCHECK" in f_df
    assert "read_only: true" in compose and "no-new-privileges:true" in compose
    assert "cap_drop:" in compose and "docker.sock" not in compose and "privileged: true" not in compose
    assert "127.0.0.1:8000:8000" in compose and "127.0.0.1:3000:8080" in compose
    for hdr in ("Content-Security-Policy", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy", "no-store, no-cache", "client_max_body_size 10m;"):
        assert hdr in nginx, f"Missing Nginx directive: {hdr}"
    assert "permissions:\n  contents: read" in wf
    assert "run_eval_v2.py" in wf


def test_eval_v2_outputs_and_zero_leakage():
    v2 = json.loads((ROOT / "evals/results/eval_results_v2.json").read_text(encoding="utf-8"))
    assert v2["query_count"] >= 50
    for mode in ("B_scoped_keyword", "C_scoped_adaptive_no_fb", "D_scoped_adaptive_with_fb"):
        assert v2["modes"][mode]["cross_env_leakage_count"] == 0
        assert v2["modes"][mode]["cross_service_leakage_count"] == 0
    assert v2["modes"]["A_unscoped_keyword"]["cross_env_leakage_count"] > 0
    assert (ROOT / "evals/results/eval_results_v2.csv").is_file()
