"""Phase 0 security regression tests.

Verifies:
- SEC-02: strict rule_id allowlist, path traversal rejection, symlink escape rejection
- SEC-03 / SEC-09 / SEC-13: fail-closed auth, separation of duties, WS auth & Origin
- SEC-04: migration 010 RLS coverage across all tables, views, and RPC functions
- SEC-05: Hindsight cross-service/cross-environment strict tag scoping
- SEC-06 / SEC-07: credential redaction on /api/hindsight/retain, image upload limits
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.guardrails import rules
from app.routes import experiences, guardrails, hindsight, websocket as ws_routes
from app.routes import demo, events, incidents, postmortems, predictions
from app.services.experience_library import ExperienceLibrary
from app.services.hindsight_service import HindsightMemoryService

ROOT = Path(__file__).resolve().parents[2]


def _make_valid_rule(rule_id: str = "checkout-db-pool-budget", version: int = 1) -> dict:
    return {
        "schema_version": 1,
        "rule_id": rule_id,
        "version": version,
        "status": "active",
        "class": "k8s-deployment-db-pool",
        "title": "Synthetic rule",
        "incident": {"id": "INC-SEC-1", "title": "Synthetic incident"},
        "evidence": {"reference": "ref-1", "quote": "synthetic evidence"},
        "target": {"namespace": "prod", "deployment": "checkout-api", "container": "checkout-api"},
        "manifests": ["deploy/prod/checkout-api/deployment.yaml"],
        "allocation": {"connections": 160, "source": "synthetic review"},
        "review": {"status": "reviewed", "reviewed_by": ["synthetic-reviewer"]},
    }


# ── SEC-02: Path traversal & symlink containment ────────────────────────────


@pytest.mark.parametrize(
    "bad_id",
    [
        "../escaped",
        "../../etc/evil",
        "sub/rule",
        "sub\\rule",
        "/tmp/absolute",
        "UpperCase",
        "-leading-hyphen",
        "rule;rm",
        "rule\x00null",
        "",
        "a" * 65,
    ],
)
def test_rule_id_traversal_and_invalid_names_rejected(tmp_path, bad_id):
    rule = _make_valid_rule(rule_id=bad_id)
    problems = rules.validate_rule(rule)
    assert any(p["code"] == "rule-id" for p in problems), f"Expected rejection for {bad_id!r}"
    with pytest.raises(rules.RuleError):
        rules.save_rule(rule, tmp_path / "rules")
    # Nothing escaped to tmp_path parent either.
    assert not any(tmp_path.glob("*.json"))


def test_rule_version_rejects_boolean(tmp_path):
    rule = _make_valid_rule()
    rule["version"] = True
    assert any(p["code"] == "version" for p in rules.validate_rule(rule))
    with pytest.raises(rules.RuleError):
        rules.save_rule(rule, tmp_path / "rules")


def test_save_rule_rejects_symlinked_directory(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link_dir = tmp_path / "rules-link"
    link_dir.symlink_to(outside)
    with pytest.raises(rules.RuleError, match="symlink"):
        rules.save_rule(_make_valid_rule(), link_dir)
    assert list(outside.glob("*")) == []


def test_save_rule_rejects_symlinked_target_file(tmp_path):
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir()
    outside_file = tmp_path / "victim.json"
    outside_file.write_text('{"keep": true}\n', encoding="utf-8")
    (rules_dir / "checkout-db-pool-budget.v1.json").symlink_to(outside_file)
    with pytest.raises(rules.RuleError, match="symlink"):
        rules.save_rule(_make_valid_rule(), rules_dir, allow_overwrite=True)
    assert outside_file.read_text(encoding="utf-8") == '{"keep": true}\n'


def test_load_rules_skips_symlinked_files(tmp_path):
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir()
    outside_file = tmp_path / "secret.json"
    outside_file.write_text("{}", encoding="utf-8")
    (rules_dir / "evil.v1.json").symlink_to(outside_file)
    loaded, issues = rules.load_rules(rules_dir)
    assert loaded == []
    assert any(i["code"] == "rule-symlink" for i in issues)


def test_legitimate_rule_create_save_and_load_succeeds(tmp_path):
    rules_dir = tmp_path / "rules"
    saved = rules.save_rule(_make_valid_rule("payments-db-pool-2026", version=2), rules_dir)
    assert saved.resolve().parent == rules_dir.resolve()
    assert saved.name == "payments-db-pool-2026.v2.json"
    loaded = rules.find_rule("payments-db-pool-2026", 2, rules_dir)
    assert loaded.rule["allocation"]["connections"] == 160


# ── SEC-03 / SEC-09 / SEC-13: Fail-closed authorization matrix ──────────────


@pytest.fixture
def sec_app(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "")
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "")
    monkeypatch.setattr(settings, "NOTIFICATION_SECRET", "")
    monkeypatch.setattr(settings, "EXPERIENCE_REVIEW_SECRET", "")
    monkeypatch.setattr(settings, "ENABLE_DEMO_ROUTES", False)
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "")
    monkeypatch.setattr(settings, "CORS_ORIGINS", ["http://localhost:3000"])
    monkeypatch.setattr(experiences, "_library", ExperienceLibrary())
    monkeypatch.setattr(experiences, "_seed_done", True)
    monkeypatch.setenv("DEJAVU_RULE_DIR", str(tmp_path / "rules"))
    monkeypatch.setenv("DEJAVU_DRAFT_DIR", str(tmp_path / "drafts"))

    app = FastAPI()
    for r in (
        incidents.router, events.router, postmortems.router, predictions.router,
        guardrails.router, experiences.router, hindsight.router, demo.router, ws_routes.router,
    ):
        app.include_router(r)
    return app


def test_fail_closed_503_when_secrets_unconfigured(sec_app):
    with TestClient(sec_app) as client:
        assert client.get("/api/incidents/").status_code == 503
        assert client.get("/api/guardrails/rules").status_code == 503
        assert client.get("/api/experiences").status_code == 503
        assert client.get("/api/hindsight/status").status_code == 503
        assert client.post("/api/guardrails/rules/adopt", json={"rule": _make_valid_rule(), "reviewed_by": ["x"]}).status_code == 503
        assert client.post("/api/guardrails/notifications/preferences/test", json={}).status_code == 503
        assert client.post("/api/guardrails/notifications/ingest", json={
            "service": "s", "environment": "e", "commit_sha": "a" * 40, "rule_id": "r", "check_state": "passed",
        }).status_code == 503


def test_api_token_required_and_cannot_escalate_to_admin(sec_app, monkeypatch):
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "api-tok-123")
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "admin-tok-456")
    monkeypatch.setattr(settings, "NOTIFICATION_SECRET", "notif-tok-789")
    monkeypatch.setattr(settings, "EXPERIENCE_REVIEW_SECRET", "review-tok-000")

    api_h = {"Authorization": "Bearer api-tok-123"}
    admin_h = {"Authorization": "Bearer admin-tok-456"}

    with TestClient(sec_app) as client:
        # Missing/wrong token -> 401
        assert client.get("/api/guardrails/rules").status_code == 401
        assert client.get("/api/guardrails/rules", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get("/api/experiences").status_code == 401
        assert client.get("/api/hindsight/status").status_code == 401
        assert client.post("/api/events/text", json={"incident_id": str(uuid4()), "content": "hi"}).status_code == 401

        # Valid API token succeeds on workspace read
        assert client.get("/api/guardrails/rules", headers=api_h).status_code == 200
        assert client.get("/api/experiences", headers=api_h).status_code == 200
        assert client.get("/api/hindsight/status", headers=api_h).status_code == 200

        # Valid API token CANNOT access admin-only endpoints -> 403
        assert client.post("/api/guardrails/rules/adopt", json={"rule": _make_valid_rule(), "reviewed_by": ["r"]}, headers=api_h).status_code == 403
        assert client.post("/api/guardrails/notifications/preferences", json={}, headers=api_h).status_code == 403
        assert client.post("/api/guardrails/notifications/preferences/test", json={}, headers=api_h).status_code == 403
        assert client.post("/api/hindsight/retain", json={"content": "poison"}, headers=api_h).status_code == 403
        assert client.delete(f"/api/incidents/{uuid4()}", headers=api_h).status_code == 403
        assert client.delete("/api/experiences/exp-123", headers=api_h).status_code == 403

        # Admin token succeeds on rule adoption (and still rejects traversal!)
        ok_adopt = client.post("/api/guardrails/rules/adopt", json={"rule": _make_valid_rule("valid-rule-1"), "reviewed_by": ["lead"]}, headers=admin_h)
        assert ok_adopt.status_code == 200
        bad_adopt = client.post("/api/guardrails/rules/adopt", json={"rule": _make_valid_rule("../escape"), "reviewed_by": ["lead"]}, headers=admin_h)
        assert bad_adopt.status_code == 422

        # Admin token cannot be bypassed with API token for demo routes when disabled
        assert client.post("/api/demo/seed", headers=api_h).status_code == 403
        assert client.post("/api/demo/seed", headers=admin_h).status_code == 401

        # DraftRequest rejects traversal rule_id
        bad_draft = client.post("/api/guardrails/rules/draft", json={"rule_id": "../evil", "allocation": 10}, headers=api_h)
        assert bad_draft.status_code == 422


def test_websocket_auth_and_origin_checks(sec_app, monkeypatch):
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "ws-tok-123")
    with TestClient(sec_app) as client:
        # Missing token rejected
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws/c1"):
                pass
        assert exc.value.code == 1008

        # Wrong origin rejected even with valid token
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(
                "/ws/c1",
                headers={"Authorization": "Bearer ws-tok-123", "Origin": "https://evil.example.com"},
            ):
                pass
        assert exc.value.code == 1008

        # Valid token & allowed origin accepted
        with client.websocket_connect(
            "/ws/c1",
            headers={"Authorization": "Bearer ws-tok-123", "Origin": "http://localhost:3000"},
        ) as ws:
            ws.send_json({"action": "subscribe_incident", "incident_id": str(uuid4())})
            assert ws.receive_json()["type"] == "subscription_denied"


# ── SEC-05: Hindsight cross-service / cross-env isolation ───────────────────


def test_hindsight_local_and_cloud_enforce_strict_tag_matching(monkeypatch):
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "")
    svc = HindsightMemoryService()

    async def run_local():
        await svc.retain_event(
            incident_id="inc-1", event_type="observation",
            content="checkout pool exhausted 255 > 160",
            service="payments", environment="staging",
        )
        assert await svc.recall_for_action("checkout pool exhausted", service="payments", environment="prod") == []
        assert await svc.recall_for_action("checkout pool exhausted", service="billing", environment="staging") == []
        hits = await svc.recall_for_action("checkout pool exhausted", service="payments", environment="staging")
        assert len(hits) == 1

    asyncio.run(run_local())

    # Verify cloud call sends tags_match='all_strict'
    mock_client = MagicMock()
    mock_client.acreate_bank = AsyncMock()
    mock_client.arecall = AsyncMock(return_value=SimpleNamespace(results=[]))
    mock_client.areflect = AsyncMock(return_value=SimpleNamespace(text="ok"))
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "https://hindsight.invalid")
    monkeypatch.setattr(svc, "_get_client", lambda: mock_client)

    async def run_cloud():
        await svc.recall_for_action("pool", service="checkout-api", environment="prod")
        await svc.reflect_on_incident("pool", service="checkout-api", environment="prod")

    asyncio.run(run_cloud())
    assert mock_client.arecall.await_args.kwargs["tags_match"] == "all_strict"
    assert mock_client.areflect.await_args.kwargs["tags_match"] == "all_strict"


def test_hindsight_retain_route_redacts_credentials(sec_app, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "admin-tok")
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "")
    captured = {}

    async def fake_retain(content, **kwargs):
        captured["content"] = content
        return {"retained": True, "mode": "local-fallback"}

    monkeypatch.setattr(hindsight.hindsight_service, "retain_text", fake_retain)
    with TestClient(sec_app) as client:
        res = client.post(
            "/api/hindsight/retain",
            json={"content": "DB failure password=SuperSecretValue999"},
            headers={"Authorization": "Bearer admin-tok"},
        )
    assert res.status_code == 200
    assert "SuperSecretValue999" not in captured["content"]


# ── SEC-07: Image upload size & magic-byte validation ───────────────────────


def test_image_upload_rejects_non_image_and_oversized(sec_app, monkeypatch):
    monkeypatch.setattr(settings, "SCREEN_CAPTURE_ENABLED", True)
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "api-tok")
    headers = {"Authorization": "Bearer api-tok"}
    with TestClient(sec_app) as client:
        bad_type = client.post(
            "/api/events/image",
            params={"incident_id": str(uuid4())},
            files={"image": ("evil.png", b"not-a-real-image", "image/png")},
            headers=headers,
        )
        assert bad_type.status_code == 415

        oversized = client.post(
            "/api/events/image",
            params={"incident_id": str(uuid4())},
            files={"image": ("huge.png", b"\x89PNG\r\n\x1a\n" + b"0" * (10 * 1024 * 1024 + 10), "image/png")},
            headers=headers,
        )
        assert oversized.status_code == 413


# ── SEC-04: Migration 010 SQL RLS audit ─────────────────────────────────────


def test_migration_010_locks_down_all_tables_and_rpcs():
    sql = (ROOT / "backend/migrations/010_security_rls_hardening.sql").read_text(encoding="utf-8")
    expected_tables = [
        "incidents", "events", "post_mortems", "predictions",
        "notification_preferences", "notification_events", "notification_deliveries", "notification_pr_revisions",
        "experiences", "imported_experiences",
        "experience_reviews", "experience_incident_contexts", "experience_advisories",
    ]
    for tbl in expected_tables:
        assert f"ALTER TABLE IF EXISTS public.{tbl} ENABLE ROW LEVEL SECURITY;" in sql
        assert f"TO service_role" in sql
        assert tbl in sql
    assert "FROM PUBLIC, anon, authenticated;" in sql
    assert "DROP POLICY IF EXISTS \"Allow all for service role\"" in sql
    for rpc in ("search_similar_events", "get_incident_timeline", "increment_warning_count"):
        assert f"REVOKE ALL ON FUNCTION public.{rpc}" in sql
    for view in ("active_incidents", "incident_event_count", "prediction_accuracy"):
        assert f"ALTER VIEW IF EXISTS public.{view} SET (security_invoker = true);" in sql
