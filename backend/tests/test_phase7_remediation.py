import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.models.incident_memory import IncidentMemoryRecord
from app.routes import incidents
from app.services.adaptive_retrieval import FeedbackLedger
from app.services.ai_provider import OpenAICompatibleProvider, ProviderError, ProviderUnavailableError
from dejavu_ops.client import LocalJsonMemoryStore


def test_offline_incident_lifecycle(monkeypatch):
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "test-operator")
    app = FastAPI()
    app.include_router(incidents.router)
    with TestClient(app, headers={"Authorization": "Bearer test-operator"}) as client:
        response = client.post("/api/incidents/", json={"title": "Synthetic offline incident"})
        assert response.status_code == 200
        incident = response.json()
        assert client.get("/api/incidents/").json() == [incident]
        assert client.get(f"/api/incidents/{incident['id']}").json() == incident
        assert client.post(f"/api/incidents/{incident['id']}/resolve").json()["resolved_at"]
        assert client.get("/api/incidents/?status=active").json() == []


@pytest.mark.parametrize("endpoint", [
    "http://external.invalid/v1", "https://user@external.invalid", "https://external.invalid?token=test",
])
def test_unsafe_destination_is_rejected_before_transport(endpoint):
    with pytest.raises(ProviderUnavailableError):
        OpenAICompatibleProvider(endpoint, "synthetic-model")


def test_model_transport_redacts_and_rejects_redirect(monkeypatch):
    client_type = httpx.AsyncClient
    requests = []

    def fake_transport(request):
        requests.append(request)
        assert request.url.host == "127.0.0.1"
        assert b"synthetic-password" not in request.content
        assert b"[PASSWORD]" in request.content
        assert "authorization" not in request.headers
        return httpx.Response(307, headers={"Location": "https://unapproved.invalid/"})

    def client(**options):
        assert options["follow_redirects"] is options["trust_env"] is False
        return client_type(transport=httpx.MockTransport(fake_transport), **options)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    provider = OpenAICompatibleProvider("http://127.0.0.1:12345/v1", "synthetic-model")
    with pytest.raises(ProviderError, match="307"):
        asyncio.run(provider.complete_text("Synthetic log: password=synthetic-password"))
    assert len(requests) == 1


def test_review_compare_and_set_does_not_clobber_another_writer(tmp_path):
    a = LocalJsonMemoryStore(tmp_path / "records.json")
    b = LocalJsonMemoryStore(tmp_path / "records.json")
    item = IncidentMemoryRecord(incident_id="it", title="initial", service="local", environment="local")
    assert a.save_if_unchanged(item, None)
    b.save(item.model_copy(update={"title": "fresh"}))
    assert not a.save_if_unchanged(item.model_copy(update={"title": "stale"}), item)
    assert a.get("it").title == "fresh"


def test_feedback_reader_refreshes_after_another_writer(tmp_path):
    path = tmp_path / "ledger.json"
    reader = FeedbackLedger(path)
    FeedbackLedger(path).record(
        incident_id="it", actor_id="operator", service="local", environment="local",
        vote="useful", action_outcome="unverified",
    )
    assert reader.adjustment_for("it", "local", "local") == (0.12, 1)
