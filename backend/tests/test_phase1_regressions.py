"""Phase 1 regression tests — written to reproduce confirmed defects BEFORE fixes.

Covers all 8 functional bugs from the Phase 0/Phase 1 audit:
1. Post-mortem generation KeyError: 'action' (postmortem_engine -> gemini_service)
2. Post-mortem warning collection incorrectly includes the current incident
3. Prediction generation endpoint crashes because _store_and_broadcast returns None
4. CLI notify without --github raises NameError: _git
5. Slack listener uses synchronous App with async def handlers
6. Slack attachment retrieval expects files_info()["content"] instead of fetching url_private
7. Broken sys.path imports in agents/screen-capture/capture.py and agents/slack-listener/listen.py
8. Experience library generates invalid "db_pool_size <= N/A" draft rule constraint
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings
from app.models.event import Event, EventSource, EventType
from app.models.incident import Incident, IncidentStatus
from app.models.prediction import Prediction
from app.routes import predictions as prediction_routes
from app.services.cascade_prediction import CascadePredictionService
from app.services.experience_library import DEMO_EXPERIENCES, ExperienceLibrary
from app.services.gemini_service import GeminiService
from app.services.postmortem_engine import PostMortemEngine


def _load_guardrail_cli():
    spec = importlib.util.spec_from_file_location("p1_guardrail_cli", ROOT / "tools/dejavu_guardrail.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── Bug 1 & Bug 2: PostMortemEngine warning collection & key contract ────────


def test_bug1_and_bug2_postmortem_excludes_current_incident_and_matches_gemini_keys():
    current_id = uuid4()
    past_id = uuid4()
    now = datetime.now(timezone.utc)
    incident = Incident(id=current_id, title="Live DB incident", status=IncidentStatus.ACTIVE, started_at=now)
    action_event = Event(
        id=uuid4(), incident_id=current_id, timestamp=now,
        source=EventSource.SLACK, actor="alice", type=EventType.ACTION,
        content="Restart auth-service", embedding=[0.1, 0.2, 0.3], confidence=0.9,
    )

    memory = SimpleNamespace(
        get_incident=AsyncMock(return_value=incident),
        get_events=AsyncMock(return_value=[action_event]),
        search_similar_events=AsyncMock(return_value=[
            {"event_id": str(action_event.id), "incident_id": str(current_id), "similarity": 1.0},
            {"event_id": str(uuid4()), "incident_id": str(past_id), "similarity": 0.91},
        ]),
        save_post_mortem=AsyncMock(side_effect=lambda pm: {**pm, "id": str(uuid4()), "generated_at": now.isoformat()}),
    )

    gs = GeminiService.__new__(GeminiService)
    gs._use_lt = False
    gs._complete_text = AsyncMock(
        return_value='{"summary":"ok","timeline":[],"root_cause_hypothesis":"pool","actions_and_outcomes":[],"contributing_factors":[],"follow_up_items":[]}'
    )

    engine = PostMortemEngine(memory, gs)
    engine.prediction_service.get_predictions = AsyncMock(return_value=[])

    # Bug 2: _collect_warnings must exclude current incident's own events
    warnings = asyncio.run(engine._collect_warnings(current_id, [action_event]))
    assert len(warnings) == 1
    assert warnings[0]["incident_id"] == str(past_id)
    assert warnings[0]["action"] == "Restart auth-service"
    assert warnings[0]["similarity"] == 0.91

    # Bug 1: full generate_post_mortem must not raise KeyError: 'action'
    pm = asyncio.run(engine.generate_post_mortem(current_id))
    assert pm["summary"] == "ok"


# ── Bug 3: Prediction generation returns None from _store_and_broadcast ──────


def test_bug3_prediction_generate_returns_saved_prediction(monkeypatch):
    inc_id = uuid4()
    now = datetime.now(timezone.utc)
    pred = Prediction(
        incident_id=inc_id,
        predicted_failure="Checkout cascade",
        confidence=0.82,
        time_to_failure_minutes=8,
        causal_chain=[],
        suggested_action="Reduce pool size",
    )
    saved = Prediction(
        id=uuid4(), incident_id=inc_id, created_at=now,
        predicted_failure=pred.predicted_failure, confidence=pred.confidence,
        time_to_failure_minutes=pred.time_to_failure_minutes,
        causal_chain=[], suggested_action=pred.suggested_action,
    )

    svc = CascadePredictionService(SimpleNamespace(client=MagicMock()), MagicMock())
    monkeypatch.setattr(svc, "save_prediction", AsyncMock(return_value=saved))
    monkeypatch.setattr(svc, "generate_prediction", AsyncMock(return_value=pred))
    monkeypatch.setattr(prediction_routes, "prediction_service", svc)
    monkeypatch.setattr(settings, "API_ACCESS_TOKEN", "p1-api-token")

    from app.websocket.manager import ws_manager
    monkeypatch.setattr(ws_manager, "send_prediction", AsyncMock())

    result = asyncio.run(svc._store_and_broadcast(inc_id, pred))
    assert result is not None
    assert result.id == saved.id

    app = FastAPI()
    app.include_router(prediction_routes.router)
    with TestClient(app, headers={"Authorization": "Bearer p1-api-token"}) as client:
        resp = client.post(f"/api/predictions/generate/{inc_id}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == str(saved.id)


# ── Bug 4: CLI notify without --github raises NameError: _git ────────────────


def test_bug4_cli_notify_local_mode_defines_git_and_accepts_env_secret(monkeypatch, tmp_path):
    cli = _load_guardrail_cli()
    assert hasattr(cli, "_git"), "tools/dejavu_guardrail.py must define _git"
    result_file = tmp_path / "result.json"
    result_file.write_text('{"check_state":"passed","conclusion":"success","summary":"ok"}', encoding="utf-8")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("NOTIFICATION_SECRET", "synthetic-env-secret")

    fake_resp = MagicMock()
    fake_resp.__enter__.return_value = fake_resp
    fake_resp.read.return_value = b'{"accepted":true}'
    with MagicMock() as _:
        from unittest.mock import patch
        with patch("urllib.request.urlopen", return_value=fake_resp) as mock_open:
            code = cli.main([
                "notify",
                "--rules", str(ROOT / ".dejavu/rules"),
                "--app-url", "https://example.invalid",
                "--result-file", str(result_file),
            ])
    assert code == 0
    req = mock_open.call_args.args[0]
    assert req.headers["X-notification-secret"] == "synthetic-env-secret"


# ── Bug 5 & Bug 6: Slack listener async app & attachment download ────────────


def test_bug5_and_bug6_slack_listener_uses_async_app_and_authenticated_download():
    from app.services import slack_listener

    src = inspect.getsource(slack_listener)
    assert "AsyncApp" in src
    assert 'response["content"]' not in src
    assert "url_private" in src


# ── Bug 7: Broken import paths in agents/ ────────────────────────────────────


@pytest.mark.parametrize(
    "agent_path",
    [
        ROOT / "agents/screen-capture/capture.py",
        ROOT / "agents/slack-listener/listen.py",
    ],
)
def test_bug7_agent_import_path_resolves_to_real_backend(agent_path):
    text = agent_path.read_text(encoding="utf-8")
    assert "'..', '..', 'backend'" in text or '"..", "..", "backend"' in text or 'parents[2] / "backend"' in text


# ── Bug 8: ExperienceLibrary draft rule constraint must not emit <= N/A ─────


def test_bug8_experience_draft_rule_never_emits_na_allocation():
    async def run():
        lib = ExperienceLibrary()
        from app.models.experience import ExperienceCreate
        exp = await lib.create_experience(ExperienceCreate(**DEMO_EXPERIENCES[0]))
        draft = await lib.create_draft_rule_from_experience(exp.id, "checkout-api", "prod")
        assert draft is not None
        assert "N/A" not in draft.candidate_constraint
        assert "allocation" in draft.candidate_constraint.lower() or "verified" in draft.candidate_constraint.lower()

    asyncio.run(run())
