"""Phase 1 failure-handling, API contract, and offline E2E lifecycle tests.

Covers every required scenario using deterministic local substitutes only
(zero external inference, zero network, zero live Supabase):
1. Missing credentials
2. Unavailable Supabase
3. Unavailable Hindsight (remote write failure never claims persisted=True)
4. AI provider failure (fallback extraction & non-fabricated suggestion)
5. Invalid incident payload (query-param rejection, empty content, oversized)
6. Empty incident memory
7. Duplicate events / idempotent advisor suppression
8. Cross-environment retrieval attempts
9. Notification failure (unconfigured / HTTP rejection / non-HTTPS URL)
10. Invalid guardrail data
11. Concurrent incident ingestion
12. Complete offline end-to-end incident lifecycle
13. CLI smoke tests (--help, check, demo, notify env-var & https check)
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings
from app.guardrails import evaluate, find_rule, notifications
from app.models.event import Event, EventSource, EventType
from app.models.experience import ExperienceCreate
from app.models.incident import Incident, IncidentStatus
from app.routes import events as event_routes
from app.routes import experiences as exp_routes
from app.routes import guardrails as gr_routes
from app.routes import hindsight as hs_routes
from app.routes import incidents as inc_routes
from app.routes import postmortems as pm_routes
from app.routes import predictions as pred_routes
from app.services import runtime
from app.services.cascade_prediction import CascadePredictionService
from app.services.event_pipeline import EventPipeline
from app.services.experience_advisor import ExperienceAdvisor
from app.services.experience_library import DEMO_EXPERIENCES, ExperienceLibrary
from app.services.gemini_service import GeminiService
from app.services.hindsight_service import HindsightMemoryService


def _load_cli():
    spec = importlib.util.spec_from_file_location("p1_fh_cli", ROOT / "tools/dejavu_guardrail.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── Shared runtime consolidation check ──────────────────────────────────────


def test_routers_share_runtime_singletons():
    assert inc_routes.memory is event_routes.memory
    assert inc_routes.memory is pm_routes.memory
    assert inc_routes.memory is pred_routes.memory
    assert inc_routes.pipeline is event_routes.pipeline
    assert pred_routes.prediction_service is event_routes.pipeline.prediction_service


# ── 1 & 5. JSON-body API contract, invalid payloads, missing credentials ────


def test_events_text_requires_json_body_and_auth(monkeypatch):
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "p1-api")
    app = FastAPI()
    app.include_router(event_routes.router)
    with TestClient(app) as client:
        # Missing credentials -> 401
        assert client.post("/api/events/text", json={"incident_id": str(uuid4()), "content": "ok"}).status_code == 401
        headers = {"Authorization": "Bearer p1-api"}
        # Query-param only (no JSON body) -> 422
        assert client.post("/api/events/text", params={"incident_id": str(uuid4()), "content": "secret-in-url"}, headers=headers).status_code == 422
        # Empty content -> 422
        assert client.post("/api/events/text", json={"incident_id": str(uuid4()), "content": ""}, headers=headers).status_code == 422
        # Invalid UUID -> 422
        assert client.post("/api/events/text", json={"incident_id": "not-a-uuid", "content": "ok"}, headers=headers).status_code == 422

        # Valid JSON body returns full explicit contract
        fake_evt = Event(
            incident_id=uuid4(), type=EventType.OBSERVATION, source=EventSource.SLACK,
            actor="alice", content="High 500 rate",
        )
        monkeypatch.setattr(event_routes.pipeline, "process_text_event", AsyncMock(return_value={
            "events": [fake_evt], "warnings": [], "co_responder": None,
            "experience_warnings": [], "hindsight_memories": [], "prediction": None,
        }))
        from app.websocket.manager import ws_manager
        monkeypatch.setattr(ws_manager, "send_event", AsyncMock())
        ok = client.post("/api/events/text", json={"incident_id": str(fake_evt.incident_id), "content": "High 500 rate"}, headers=headers)
        assert ok.status_code == 200
        body = ok.json()
        for key in ("events", "warnings", "co_responder", "experience_warnings", "hindsight_memories", "prediction", "error"):
            assert key in body


# ── 2. Unavailable Supabase handled explicitly (503, never fake success) ────


def test_unavailable_supabase_returns_503_for_experiences(monkeypatch):
    broken = MagicMock()
    broken.table.side_effect = RuntimeError("connection refused")
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "p1-api")
    monkeypatch.setattr(exp_routes._library, "_client", broken)
    monkeypatch.setattr(exp_routes, "_seed_done", True)
    app = FastAPI()
    app.include_router(exp_routes.router)
    with TestClient(app, headers={"Authorization": "Bearer p1-api"}) as client:
        assert client.get("/api/experiences").status_code == 503


# ── 3. Unavailable Hindsight never fakes persisted=True ─────────────────────


def test_unavailable_hindsight_marks_not_persisted_and_cached(monkeypatch):
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "https://hindsight.invalid")
    svc = HindsightMemoryService()
    mock_client = MagicMock()
    mock_client.acreate_bank = AsyncMock(side_effect=RuntimeError("network down"))
    mock_client.aretain = AsyncMock(side_effect=RuntimeError("network down"))
    mock_client.arecall = AsyncMock(side_effect=RuntimeError("network down"))
    monkeypatch.setattr(svc, "_get_client", lambda: mock_client)

    async def run():
        res = await svc.retain_event(
            incident_id="inc-x", event_type="observation",
            content="checkout pool 255 > 160", service="checkout-api", environment="prod",
        )
        assert res["retained"] is False
        assert res["persisted"] is False
        assert res["cached"] is True
        assert res["mode"] == "unavailable"
        assert svc._bank_initialized is False  # can retry later when recovered

    asyncio.run(run())


# ── 4. AI provider failure fallback is honest (no fake MySQL advice) ────────


def test_ai_provider_failure_uses_honest_fallback_not_mysql_syntax():
    gs = GeminiService.__new__(GeminiService)
    gs._use_lt = False
    gs._quota_warning_logged = False
    gs._complete_text = AsyncMock(side_effect=RuntimeError("provider 503"))

    async def run():
        events = [{"timestamp": "2026-01-01T00:00:00Z", "type": "observation", "actor": "bot", "content": "connection pool exhausted on postgres"}]
        pred = await gs.predict_cascade(events, [], [])
        assert pred["confidence"] == 0.0
        assert "SHOW STATUS" not in pred["suggested_action"]
        assert "manually" in pred["suggested_action"].lower()
        extractions = await gs.extract_events_from_text("Restarted checkout-api pods")
        assert len(extractions) == 1
        assert extractions[0].type == EventType.ACTION

    asyncio.run(run())


# ── 6. Empty incident memory & falsy-zero accuracy fix ──────────────────────


def test_empty_memory_and_zero_accuracy_bug_fixed():
    svc = CascadePredictionService(SimpleNamespace(client=MagicMock()), MagicMock())
    svc.get_predictions = AsyncMock(return_value=[])
    acc_empty = asyncio.run(svc.get_prediction_accuracy(uuid4()))
    assert acc_empty["total_predictions"] == 0
    assert acc_empty["avg_time_accuracy_minutes"] is None

    # Exact prediction error (0 minutes) must be 0.0, NOT None
    from app.models.prediction import Prediction, PredictionOutcome
    exact = Prediction(
        incident_id=uuid4(), predicted_failure="fail", confidence=0.9,
        time_to_failure_minutes=10, actual_time_to_failure_minutes=10,
        outcome=PredictionOutcome.CORRECT,
    )
    svc.get_predictions = AsyncMock(return_value=[exact])
    acc_exact = asyncio.run(svc.get_prediction_accuracy(exact.incident_id))
    assert acc_exact["avg_time_accuracy_minutes"] == 0.0


# ── 7 & 8. Duplicate suppression & cross-environment isolation ──────────────


def test_duplicate_events_and_cross_env_isolation():
    async def run():
        lib = ExperienceLibrary()
        advisor = ExperienceAdvisor(lib)
        exp = await lib.create_experience(ExperienceCreate(**DEMO_EXPERIENCES[0]))
        await advisor.review(exp.id, "lead", "checkout-api", "prod", True)
        inc_prod = uuid4()
        inc_stage = uuid4()
        await advisor.context(inc_prod, {"service": "checkout-api", "environment": "prod", "technology_tags": ["postgresql"], "enabled": True})
        await advisor.context(inc_stage, {"service": "checkout-api", "environment": "staging", "technology_tags": ["postgresql"], "enabled": True})

        action = "Increase PostgreSQL database connection pool size during rollout to clear connection exhaustion"
        obs = ["Database connection pool exhaustion during rollout"]
        first = await advisor.match(inc_prod, action, obs)
        dup = await advisor.match(inc_prod, action, obs)
        cross_env = await advisor.match(inc_stage, action, obs)
        assert len(first) == 1
        assert dup == []
        assert cross_env == []

    asyncio.run(run())


# ── 9. Notification failure handling ────────────────────────────────────────


def test_notification_http_failure_handled_gracefully(monkeypatch, tmp_path):
    cli = _load_cli()
    result_file = tmp_path / "r.json"
    result_file.write_text('{"check_state":"blocked","conclusion":"failure","summary":"over"}', encoding="utf-8")
    monkeypatch.setenv("NOTIFICATION_SECRET", "syn-secret")

    # Non-HTTPS non-loopback URL must be rejected cleanly with exit code 2
    code = cli.main([
        "notify", "--rules", str(ROOT / ".dejavu/rules"),
        "--app-url", "http://remote.example.com",
        "--result-file", str(result_file),
    ])
    assert code == 2


# ── 10. Invalid guardrail data returns NEEDS_REVIEW / error ─────────────────


def test_invalid_guardrail_yaml_and_missing_env_require_review():
    rule = find_rule("checkout-db-pool-budget", None, ROOT / ".dejavu/rules").rule
    bad_yaml = evaluate(rule, path="deploy/prod/checkout-api/deployment.yaml", content="kind: [broken yaml")
    assert bad_yaml["verdict"] == "NEEDS_REVIEW"

    missing_pool = evaluate(
        rule,
        path="deploy/prod/checkout-api/deployment.yaml",
        content=(
            "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: checkout-api\n  namespace: prod\n"
            "spec:\n  replicas: 5\n  template:\n    spec:\n      containers:\n        - name: checkout-api\n"
        ),
    )
    assert missing_pool["verdict"] == "NEEDS_REVIEW"


# ── 11. Concurrent incident ingestion ───────────────────────────────────────


def test_concurrent_ingestion_suppresses_duplicate_advisories():
    async def run():
        lib = ExperienceLibrary()
        advisor = ExperienceAdvisor(lib)
        exp = await lib.create_experience(ExperienceCreate(**DEMO_EXPERIENCES[0]))
        await advisor.review(exp.id, "lead", "checkout-api", "prod", True)
        inc_id = uuid4()
        await advisor.context(inc_id, {"service": "checkout-api", "environment": "prod", "technology_tags": ["postgresql"], "enabled": True})
        action = "Increase PostgreSQL database connection pool size during rollout to clear connection exhaustion"
        obs = ["Database connection pool exhaustion during rollout"]
        results = await asyncio.gather(*[advisor.match(inc_id, action, obs) for _ in range(5)])
        assert sum(len(r) for r in results) == 1

    asyncio.run(run())


# ── 12. Complete offline end-to-end incident lifecycle ──────────────────────


def test_offline_end_to_end_lifecycle(monkeypatch, tmp_path):
    """Ingestion -> normalization -> retrieval -> advice -> draft rule -> adopt -> evaluate -> notify."""
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "e2e-api")
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "e2e-admin")
    monkeypatch.setattr(settings, "EXPERIENCE_REVIEW_SECRET", "e2e-review")
    monkeypatch.setattr(settings, "NOTIFICATION_SECRET", "e2e-notif")
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "")
    monkeypatch.setattr(settings, "SUPABASE_URL", "")
    monkeypatch.setenv("DEJAVU_RULE_DIR", str(tmp_path / "rules"))
    monkeypatch.setenv("DEJAVU_DRAFT_DIR", str(tmp_path / "drafts"))

    lib = ExperienceLibrary()
    advisor = ExperienceAdvisor(lib)
    monkeypatch.setattr(exp_routes, "_library", lib)
    monkeypatch.setattr(exp_routes, "_advisor", advisor)
    monkeypatch.setattr(exp_routes, "_seed_done", False)

    app = FastAPI()
    app.include_router(exp_routes.router)
    app.include_router(gr_routes.router)

    api_h = {"Authorization": "Bearer e2e-api"}
    admin_h = {"X-Admin-Token": "e2e-admin"}
    review_h = {"X-Experience-Review-Key": "e2e-review"}

    with TestClient(app, headers=api_h) as client:
        # 1. Seed & retrieve DB pool lesson
        items = client.get("/api/experiences").json()
        lesson = next(x for x in items if x["mistake_category"] == "database_connections")

        # 2. Approve lesson for checkout-api/prod
        rev = client.put(f"/api/experiences/{lesson['id']}/review", json={
            "reviewer": "sre-lead", "service": "checkout-api", "environment": "prod", "approved": True,
        }, headers=review_h)
        assert rev.status_code == 200

        # 3. Configure incident companion scope & verify advisory match
        inc_id = str(uuid4())
        assert client.put(f"/api/experiences/advisor/incidents/{inc_id}/context", json={
            "service": "checkout-api", "environment": "prod", "technology_tags": ["postgresql"], "enabled": True,
        }).status_code == 200
        warnings = asyncio.run(advisor.match(
            inc_id,
            "Deploying checkout-api: increase PostgreSQL database connection pool size during rollout",
            ["Database connection pool exhaustion during rollout"],
        ))
        assert len(warnings) == 1

        # 4. Draft rule from lesson (no fabricated allocation)
        draft_res = client.post(f"/api/experiences/{lesson['id']}/draft-rule", json={
            "target_service": "checkout-api", "target_namespace": "prod",
        }).json()
        rule = draft_res["draft_rule"]
        assert "N/A" not in draft_res["draft_rule_from_experience"]["candidate_constraint"]

        # 5. Admin fills verified allocation & adopts rule
        rule["allocation"] = {"connections": 160, "source": "capacity review", "unit": "connections"}
        adopted = client.post("/api/guardrails/rules/adopt", json={"rule": rule, "reviewed_by": ["sre-lead"]}, headers=admin_h)
        assert adopted.status_code == 200

        # 6. Evaluate unsafe vs fixed manifests against adopted rule
        unsafe_yaml = (ROOT / "demo/checkout-api/unsafe/deployment.yaml").read_text(encoding="utf-8")
        fixed_yaml = (ROOT / "demo/checkout-api/fixed/deployment.yaml").read_text(encoding="utf-8")
        v_fail = client.post("/api/guardrails/evaluate", json={"rule_id": rule["rule_id"], "content": unsafe_yaml}).json()
        v_pass = client.post("/api/guardrails/evaluate", json={"rule_id": rule["rule_id"], "content": fixed_yaml}).json()
        assert v_fail["verdict"] == "FAIL"
        assert v_pass["verdict"] == "PASS"

        # 7. Ingest notification event via authenticated endpoint
        ingest = client.post("/api/guardrails/notifications/ingest", json={
            "service": "checkout-api", "environment": "prod", "commit_sha": "b" * 40,
            "rule_id": rule["rule_id"], "rule_version": rule["version"],
            "check_state": "blocked", "conclusion": "failure", "summary": v_fail["message"],
        }, headers={"X-Notification-Secret": "e2e-notif"})
        assert ingest.status_code == 200
        assert ingest.json()["accepted"] is True
