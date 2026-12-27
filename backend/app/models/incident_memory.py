"""Canonical incident memory schema separating confirmed facts from hypotheses.

Enforces explicit service/environment scoping, structured remediation outcomes,
evidence references, and provenance metadata so retrieval and recommendations
never conflate model-generated speculation with verified operational truth.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class VerificationStatus(str, Enum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    HYPOTHESIS = "hypothesis"
    SYNTHETIC = "synthetic"


class RemediationStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNVERIFIED = "unverified"


class EvidenceReference(BaseModel):
    ref_id: str = Field(..., min_length=1, max_length=200)
    kind: str = Field(default="log", max_length=60)  # log | metric | yaml | postmortem | event
    summary: str = Field(..., min_length=1, max_length=1000)
    url: Optional[str] = Field(default=None, max_length=500)
    verified: bool = False


class RemediationRecord(BaseModel):
    action: str = Field(..., min_length=1, max_length=1000)
    status: RemediationStatus = RemediationStatus.UNVERIFIED
    outcome_summary: str = Field(default="", max_length=1000)
    actor: Optional[str] = Field(default=None, max_length=120)
    verified: bool = False


class IncidentProvenance(BaseModel):
    source_system: str = Field(default="manual", max_length=80)  # supabase | experience_library | fixture | slack
    author: Optional[str] = Field(default=None, max_length=120)
    source_url: Optional[str] = Field(default=None, max_length=500)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    is_synthetic: bool = False
    reviewed_by: Optional[str] = None


class IncidentMemoryRecord(BaseModel):
    """Structured incident memory record used by adaptive retrieval & prevention."""

    incident_id: str = Field(..., min_length=1, max_length=160)
    title: str = Field(..., min_length=1, max_length=300)
    service: str = Field(..., min_length=1, max_length=100)
    environment: str = Field(..., min_length=1, max_length=60)

    # Confirmed facts vs model-generated speculation (strictly separate fields)
    symptoms: List[str] = Field(default_factory=list)
    error_signatures: List[str] = Field(default_factory=list)
    technology_tags: List[str] = Field(default_factory=list)
    verified_root_cause: Optional[str] = Field(default=None, max_length=2000)
    model_hypotheses: List[str] = Field(default_factory=list)

    remediation_actions: List[RemediationRecord] = Field(default_factory=list)
    recovery_outcome: Optional[str] = Field(default=None, max_length=1000)
    evidence_references: List[EvidenceReference] = Field(default_factory=list)

    # Numeric allocation/threshold metadata (only when explicitly verified)
    verified_allocation: Optional[int] = Field(default=None, gt=0)
    verified_allocation_source: Optional[str] = Field(default=None, max_length=500)

    occurred_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    provenance: IncidentProvenance = Field(default_factory=IncidentProvenance)
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED

    # Optional pre-computed vector + space identifier (never mixed across models)
    embedding: Optional[List[float]] = None
    embedding_model: Optional[str] = None
    embedding_is_semantic: bool = False

    @field_validator("service", "environment")
    @classmethod
    def _normalize_scope(cls, value: str) -> str:
        cleaned = (value or "").strip().lower()
        if not cleaned:
            raise ValueError("service and environment must be non-empty")
        return cleaned

    @field_validator("technology_tags", "error_signatures")
    @classmethod
    def _normalize_tags(cls, values: List[str]) -> List[str]:
        return [v.strip().lower() for v in (values or []) if isinstance(v, str) and v.strip()]

    def has_verified_evidence(self) -> bool:
        return bool(self.evidence_references) and any(ref.verified for ref in self.evidence_references)

    def evidence_availability(self) -> str:
        if not self.evidence_references:
            return "missing"
        if self.has_verified_evidence() and self.verified_root_cause and self.recovery_outcome:
            return "complete"
        return "partial"

    def effectiveness_score(self) -> float:
        """Historical remediation signal in [-0.5, 1.0]."""
        if not self.remediation_actions:
            return 0.0
        scores = []
        for rec in self.remediation_actions:
            if rec.status == RemediationStatus.SUCCEEDED:
                scores.append(1.0)
            elif rec.status == RemediationStatus.FAILED:
                scores.append(-0.5)
            else:
                scores.append(0.0)
        return round(sum(scores) / len(scores), 4)


class RetrievalQuery(BaseModel):
    service: str = Field(..., min_length=1, max_length=100)
    environment: str = Field(..., min_length=1, max_length=60)
    query_text: str = Field(..., min_length=1, max_length=16000)
    symptoms: List[str] = Field(default_factory=list)
    error_signatures: List[str] = Field(default_factory=list)
    technology_tags: List[str] = Field(default_factory=list)
    query_embedding: Optional[List[float]] = None
    embedding_model: Optional[str] = None
    embedding_is_semantic: bool = False
    top_k: int = Field(default=3, ge=1, le=20)
    min_evidence_score: float = Field(default=0.22, ge=0.0, le=1.0)

    @field_validator("service", "environment")
    @classmethod
    def _normalize_scope(cls, value: str) -> str:
        cleaned = (value or "").strip().lower()
        if not cleaned:
            raise ValueError("service and environment must be non-empty")
        return cleaned

    @field_validator("technology_tags", "error_signatures")
    @classmethod
    def _normalize_tags(cls, values: List[str]) -> List[str]:
        return [v.strip().lower() for v in (values or []) if isinstance(v, str) and v.strip()]


class EvidenceRecommendation(BaseModel):
    """Structured recommendation with explicit evidence, uncertainty, and approval gate.

    Intentionally exposes raw signal breakdown rather than fake confidence percentages.
    """

    incident_id: str
    title: str
    service: str
    environment: str
    advisory_only: bool = True
    requires_human_approval: bool = True
    verification_status: VerificationStatus
    is_synthetic: bool = False
    evidence_availability: str  # complete | partial | missing
    retrieval_mode: str  # semantic+adaptive | offline-deterministic
    score: float
    score_breakdown: Dict[str, float]
    supporting_incidents: List[Dict[str, str]]
    retrieval_reasons: List[str]
    similarities: List[str]
    differences: List[str]
    uncertainty_notes: List[str]
    suggested_remediations: List[Dict[str, str]]
    verification_steps: List[str]
    feedback_net_adjustment: float = 0.0
    feedback_vote_count: int = 0
