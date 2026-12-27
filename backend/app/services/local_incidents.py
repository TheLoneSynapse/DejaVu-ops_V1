"""Offline lifecycle over the same atomic JSON adapter as structured memory."""

from datetime import datetime, timezone
from pathlib import Path
import os
from uuid import UUID

from fastapi import HTTPException

from dejavu_ops.client import LocalJsonMemoryStore
from ..config import settings
from ..models.incident import Incident, IncidentCreate, IncidentStatus, IncidentUpdate
from ..models.incident_memory import IncidentMemoryRecord
from ..services.privacy_pipeline import _credential_redactions


def offline_incidents() -> bool:
    return not (settings.SUPABASE_URL and (settings.SUPABASE_SERVICE_KEY or settings.SUPABASE_KEY))


def _store() -> LocalJsonMemoryStore:
    root = Path(os.getenv("DEJAVU_STATE_DIR", Path(__file__).resolve().parents[3] / ".dejavu" / "state"))
    return LocalJsonMemoryStore(root / "local_incidents.json")


def _incident(record: IncidentMemoryRecord) -> Incident:
    return Incident(
        id=UUID(record.incident_id), title=record.title, started_at=record.occurred_at,
        resolved_at=record.resolved_at, status=IncidentStatus.RESOLVED if record.resolved_at else IncidentStatus.ACTIVE,
    )


def create(payload: IncidentCreate) -> Incident:
    now = datetime.now(timezone.utc)
    incident = Incident(title=_credential_redactions(payload.title)[0], status=payload.status, started_at=now)
    if incident.status == IncidentStatus.RESOLVED:
        incident.resolved_at = now
    _store().save(IncidentMemoryRecord(
        incident_id=str(incident.id), title=incident.title, service="local", environment="local",
        occurred_at=now, resolved_at=incident.resolved_at,
    ))
    return incident


def get(incident_id: UUID) -> Incident:
    record = _store().get(str(incident_id))
    if not record:
        raise HTTPException(404, "Incident not found.")
    return _incident(record)


def list_incidents(status: IncidentStatus | None) -> list[Incident]:
    incidents = [_incident(record) for record in _store().all_records()]
    return sorted(
        (incident for incident in incidents if status is None or incident.status == status),
        key=lambda incident: incident.started_at, reverse=True,
    )


def update(incident_id: UUID, payload: IncidentUpdate) -> Incident:
    store = _store()
    previous = store.get(str(incident_id))
    if not previous:
        raise HTTPException(404, "Incident not found.")
    changed = previous.model_copy()
    if payload.title is not None:
        changed.title = _credential_redactions(payload.title)[0]
    if payload.status == IncidentStatus.RESOLVED:
        changed.resolved_at = payload.resolved_at or previous.resolved_at or datetime.now(timezone.utc)
    elif payload.status == IncidentStatus.ACTIVE:
        changed.resolved_at = None
    if not store.save_if_unchanged(changed, previous):
        raise HTTPException(409, "Incident changed; retry the update.")
    return _incident(changed)
