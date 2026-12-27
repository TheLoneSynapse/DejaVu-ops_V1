"""Scoped incident memory with distinct intake and review operations."""

from pathlib import Path
import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from dejavu_ops.client import LocalJsonMemoryStore

from ..guardrails.prevention import PreventionProposalError, propose_guardrail_from_memory
from ..models.incident_memory import IncidentMemoryRecord, RemediationStatus, RetrievalQuery, VerificationStatus
from ..security import require_admin_auth, require_api_auth, require_memory_scope, require_review_secret
from ..services.adaptive_retrieval import AdaptiveRetriever, FeedbackLedger, FeedbackStorageError
from ..services.redaction import redact_model_input

router = APIRouter(prefix="/api/intelligence", tags=["intelligence"], dependencies=[Depends(require_api_auth)])
_ephemeral_memory = LocalJsonMemoryStore()
_ephemeral_feedback = FeedbackLedger()


def state_path(variable: str, filename: str) -> Path | None:
    raw = os.getenv(variable)
    if raw is not None:
        return Path(raw) if raw.strip() else None
    return Path(os.getenv("DEJAVU_STATE_DIR", Path(__file__).resolve().parents[3] / ".dejavu" / "state")) / filename


def memory_store() -> LocalJsonMemoryStore:
    path = state_path("DEJAVU_MEMORY_STORE_PATH", "incident_memory.json")
    try:
        return LocalJsonMemoryStore(path) if path else _ephemeral_memory
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "Incident memory storage unavailable.") from exc


def feedback_ledger() -> FeedbackLedger:
    path = state_path("DEJAVU_FEEDBACK_LEDGER_PATH", "http_feedback_ledger.json")
    try:
        return FeedbackLedger(path) if path else _ephemeral_feedback
    except (FeedbackStorageError, OSError) as exc:
        raise HTTPException(503, "Feedback storage unavailable.") from exc


def safe_record(record: IncidentMemoryRecord, principal: str) -> IncidentMemoryRecord:
    # A submitted evidence reference is not an attestation. Legacy records
    # without server review provenance are treated the same way on read.
    safe = record.model_copy(deep=True)
    safe.verification_status = VerificationStatus.UNVERIFIED
    safe.provenance.author = principal
    safe.provenance.reviewed_by = None
    safe.verified_allocation = safe.verified_allocation_source = safe.verified_root_cause = None
    safe.embedding = safe.embedding_model = None
    safe.embedding_is_semantic = False
    safe.title = redact_model_input(safe.title)
    safe.symptoms = [redact_model_input(text) for text in safe.symptoms]
    safe.model_hypotheses = [redact_model_input(text) for text in safe.model_hypotheses]
    if safe.recovery_outcome is not None:
        safe.recovery_outcome = redact_model_input(safe.recovery_outcome)
    for reference in safe.evidence_references:
        reference.verified = False
        reference.summary = redact_model_input(reference.summary)
    for action in safe.remediation_actions:
        action.verified = False
        action.status = RemediationStatus.UNVERIFIED
        action.action = redact_model_input(action.action)
        action.outcome_summary = redact_model_input(action.outcome_summary)
    return safe


def for_read(record: IncidentMemoryRecord) -> IncidentMemoryRecord:
    if record.provenance.reviewed_by:
        return record
    return safe_record(record, "unreviewed")


def scoped_record(store: LocalJsonMemoryStore, incident_id: str) -> IncidentMemoryRecord:
    record = store.get(incident_id)
    if record is None:
        raise HTTPException(404, "Incident memory record not found.")
    require_memory_scope(record.service, record.environment)
    return record


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_id: str = Field(min_length=1, max_length=160)
    service: str = Field(min_length=1, max_length=100)
    environment: str = Field(min_length=1, max_length=60)
    vote: Literal["useful", "irrelevant"]


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_ids: set[str] = Field(min_length=1, max_length=100)
    root_cause: str = Field(min_length=1, max_length=2000)
    allocation: int = Field(gt=0)
    allocation_source: str = Field(min_length=1, max_length=500)


class ProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_id: str
    rule_id: str
    version: int = Field(default=1, ge=1)
    manifests: list[str] = Field(min_length=1, max_length=50)
    previous_version: int | None = Field(default=None, ge=1)


@router.post("/memory", response_model=IncidentMemoryRecord)
def submit_memory(record: IncidentMemoryRecord, principal: str = Depends(require_admin_auth)):
    require_memory_scope(record.service, record.environment)
    store = memory_store()
    previous = store.get(record.incident_id)
    if previous and (previous.service, previous.environment) != (record.service, record.environment):
        raise HTTPException(409, "Incident ID already belongs to another scope.")
    record = safe_record(record, principal)
    if not store.save_if_unchanged(record, previous):
        raise HTTPException(409, "Incident changed; reload before submitting again.")
    return record


@router.post("/memory/{incident_id}/verify", response_model=IncidentMemoryRecord)
def verify_memory(incident_id: str, payload: ReviewRequest, reviewer: str = Depends(require_review_secret)):
    store = memory_store()
    previous = scoped_record(store, incident_id)
    record = safe_record(previous, previous.provenance.author or "unreviewed")
    if not payload.evidence_ids <= {item.ref_id for item in record.evidence_references}:
        raise HTTPException(422, "Review must reference existing evidence.")
    if not payload.root_cause.strip() or not payload.allocation_source.strip():
        raise HTTPException(422, "Review requires a root cause and source.")
    for item in record.evidence_references:
        item.verified = item.ref_id in payload.evidence_ids
    record.verified_root_cause = redact_model_input(payload.root_cause)
    record.verified_allocation = payload.allocation
    record.verified_allocation_source = redact_model_input(payload.allocation_source)
    record.provenance.reviewed_by = reviewer
    record.verification_status = VerificationStatus.SYNTHETIC if record.provenance.is_synthetic else VerificationStatus.VERIFIED
    if not store.save_if_unchanged(record, previous):
        raise HTTPException(409, "Incident changed; reload before reviewing again.")
    return record


@router.get("/memory", response_model=list[IncidentMemoryRecord])
def list_memory_records(service: str, environment: str):
    require_memory_scope(service, environment)
    return [for_read(record) for record in memory_store().list_by_scope(service, environment)]


@router.post("/retrieve")
def retrieve_evidence(query: RetrievalQuery):
    require_memory_scope(query.service, query.environment)
    records = [for_read(record) for record in memory_store().list_by_scope(query.service, query.environment)]
    result = AdaptiveRetriever(feedback_ledger()).retrieve(query, records)
    return {**vars(result), "recommendations": [r.model_dump(mode="json") for r in result.recommendations]}


@router.post("/feedback")
def submit_feedback(payload: FeedbackRequest, principal: str = Depends(require_api_auth)):
    record = scoped_record(memory_store(), payload.incident_id)
    if (record.service, record.environment) != (payload.service.strip().lower(), payload.environment.strip().lower()):
        raise HTTPException(404, "Incident memory record not found in this scope.")
    ledger = feedback_ledger()
    try:
        entry, duplicate = ledger.record(
            incident_id=record.incident_id, actor_id=principal, service=record.service,
            environment=record.environment, vote=payload.vote, action_outcome="unverified",
        )
        delta, count = ledger.adjustment_for(entry.incident_id, entry.service, entry.environment)
    except FeedbackStorageError as exc:
        raise HTTPException(503, "Feedback storage unavailable.") from exc
    return {
        "feedback_id": entry.feedback_id, "duplicate": duplicate,
        "persisted": ledger._storage_path is not None, "net_adjustment": delta, "active_vote_count": count,
    }


@router.post("/feedback/{feedback_id}/revert", dependencies=[Depends(require_admin_auth)])
def revert_feedback(feedback_id: str):
    ledger = feedback_ledger()
    entry = next((entry for entry in ledger.all_entries() if entry.feedback_id == feedback_id), None)
    if not entry:
        raise HTTPException(404, "Feedback entry not found.")
    require_memory_scope(entry.service, entry.environment)
    if not ledger.revert(feedback_id):
        raise HTTPException(404, "Feedback entry already reverted.")
    return {"reverted": True, "feedback_id": feedback_id, "persisted": ledger._storage_path is not None}


@router.post("/propose-guardrail")
def propose_guardrail(payload: ProposalRequest, principal: str = Depends(require_api_auth)):
    record = for_read(scoped_record(memory_store(), payload.incident_id))
    try:
        proposal = propose_guardrail_from_memory(
            record, rule_id=payload.rule_id, version=payload.version, manifests=payload.manifests,
            previous_version=payload.previous_version, requested_by=principal,
        )
        proposal["audit"]["is_synthetic"] = record.provenance.is_synthetic
        return proposal
    except PreventionProposalError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
