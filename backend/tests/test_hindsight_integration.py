import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.routes.hindsight import router as hindsight_router
from app.services.hindsight_service import HindsightMemoryService


def test_hindsight_local_fallback_retain_recall_reflect(monkeypatch):
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "")
    service = HindsightMemoryService()

    async def run():
        status_before = service.get_status()
        assert status_before["configured"] is False
        assert status_before["mode"] == "local-fallback"

        retain_res = await service.retain_event(
            incident_id="inc-101",
            event_type="outcome",
            content="Restarting checkout-api during PostgreSQL pool exhaustion triggered a retry storm",
            actor="sarah",
            source="slack", service="checkout-api", environment="prod",
        )
        assert retain_res["retained"] is True
        assert retain_res["mode"] == "local-fallback"

        await service.retain_feedback(
            warning_id="warn-1",
            experience_id="exp-1",
            title="DB pool exhaustion during surge",
            feedback="useful",
            service="checkout-api",
            environment="prod",
        )

        recalled = await service.recall_for_action(
            "Restarting checkout-api for PostgreSQL pool exhaustion", service="checkout-api", environment="prod"
        )
        assert len(recalled) >= 1
        assert any("PostgreSQL" in item["text"] for item in recalled)

        reflected = await service.reflect_on_incident(
            "Should we restart checkout-api during PostgreSQL pool exhaustion?", service="checkout-api", environment="prod"
        )
        assert reflected["source"] == "local-fallback"
        assert reflected["memories_used"] >= 1
        assert "PostgreSQL" in reflected["answer"]

    asyncio.run(run())


def test_hindsight_cloud_client_calls_aretain_arecall_areflect(monkeypatch):
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "https://api.hindsight.ai")
    monkeypatch.setattr(settings, "HINDSIGHT_API_KEY", "test-key")
    monkeypatch.setattr(settings, "HINDSIGHT_BANK_ID", "dejavu-test-bank")

    mock_client = MagicMock()
    mock_client.acreate_bank = AsyncMock(return_value=SimpleNamespace(bank_id="dejavu-test-bank"))
    mock_client.aretain = AsyncMock(return_value=SimpleNamespace(success=True))
    mock_client.arecall = AsyncMock(
        return_value=SimpleNamespace(
            results=[
                SimpleNamespace(
                    text="Past outage: rollout surge exceeded 160 DB connections",
                    type="experience",
                    context="approved-lesson:checkout-api:prod",
                )
            ]
        )
    )
    mock_client.areflect = AsyncMock(
        return_value=SimpleNamespace(text="Reduce DB_POOL_SIZE from 15 to 9 before rollout.")
    )

    service = HindsightMemoryService()
    monkeypatch.setattr(service, "_get_client", lambda: mock_client)

    async def run():
        res = await service.retain_lesson(
            experience_id="exp-db-pool",
            title="Pool exhaustion during rollout",
            summary="Rollout surge exceeded 160 DB connections",
            evidence="17 pods x 15 = 255 > 160",
            resolution="Lower DB_POOL_SIZE to 9",
            lessons="Check surge * pool_size before merge",
            service="checkout-api",
            environment="prod",
            reviewer="lead-sre",
        )
        assert res["mode"] == "hindsight"
        mock_client.acreate_bank.assert_awaited_once()
        mock_client.aretain.assert_awaited_once()

        recalled = await service.recall_for_action(
            "rollout checkout-api", service="checkout-api", environment="prod"
        )
        assert len(recalled) == 1
        assert recalled[0]["source"] == "hindsight"
        mock_client.arecall.assert_awaited_once()

        reflected = await service.reflect_on_incident("How to safely deploy checkout-api?", service="checkout-api", environment="prod")
        assert reflected["source"] == "hindsight"
        assert "DB_POOL_SIZE" in reflected["answer"]
        mock_client.areflect.assert_awaited_once()

    asyncio.run(run())


def test_hindsight_api_routes_and_health(monkeypatch):
    monkeypatch.setattr(settings, "HINDSIGHT_BASE_URL", "")
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "synthetic-api-token")
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "synthetic-admin-token")
    monkeypatch.setattr(settings, "OPERATOR_MEMORY_SCOPES", ["checkout-api/prod"])
    test_app = FastAPI()
    test_app.include_router(hindsight_router)
    client = TestClient(test_app, headers={"Authorization": "Bearer synthetic-api-token"})

    status = client.get("/api/hindsight/status")
    assert status.status_code == 200
    assert status.json()["bank_id"] == settings.HINDSIGHT_BANK_ID

    retained = client.post(
        "/api/hindsight/retain",
        json={
            "content": "Increase DB_POOL_SIZE to 15 caused 255 connections on checkout-api",
            "service": "checkout-api",
            "environment": "prod",
        },
        headers={"X-Admin-Token": "synthetic-admin-token"},
    )
    assert retained.status_code == 200
    assert retained.json()["retained"] is True

    recalled = client.post(
        "/api/hindsight/recall",
        json={"query": "checkout-api DB_POOL_SIZE 15", "limit": 3, "service": "checkout-api", "environment": "prod"},
    )
    assert recalled.status_code == 200
    assert recalled.json()["count"] >= 1

    reflected = client.post(
        "/api/hindsight/reflect",
        json={"query": "What happened with DB_POOL_SIZE on checkout-api?", "service": "checkout-api", "environment": "prod"},
    )
    assert reflected.status_code == 200
    assert "DB_POOL_SIZE" in reflected.json()["answer"]
