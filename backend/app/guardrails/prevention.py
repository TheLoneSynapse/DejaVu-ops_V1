"""Evidence-backed guardrail proposal gate.

Connects verified historical failure patterns to draft capacity rules while:
- refusing to invent or accept unsupported numerical thresholds,
- requiring verified evidence references and explicit human review,
- emitting an audit record and rollback command, and
- never modifying production infrastructure automatically.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..models.incident_memory import IncidentMemoryRecord, VerificationStatus
from .rules import RuleError, build_draft, is_valid_rule_id, validate_rule


class PreventionProposalError(ValueError):
    """Raised when a historical incident lacks sufficient verified evidence."""


def _evidence_digest(record: IncidentMemoryRecord) -> str:
    payload = {
        "incident_id": record.incident_id,
        "service": record.service,
        "environment": record.environment,
        "verified_root_cause": record.verified_root_cause,
        "verified_allocation": record.verified_allocation,
        "verified_allocation_source": record.verified_allocation_source,
        "evidence": [r.model_dump(mode="json") for r in record.evidence_references],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def propose_guardrail_from_memory(
    record: IncidentMemoryRecord,
    *,
    rule_id: str,
    version: int,
    manifests: List[str],
    proposed_allocation: Optional[int] = None,
    allocation_source: Optional[str] = None,
    previous_version: Optional[int] = None,
    requested_by: str = "unknown",
) -> Dict[str, Any]:
    """Validate evidence and construct a pending (non-active) rule draft with audit metadata.

    Never sets status='active' and never fabricates missing allocations.
    """
    if not is_valid_rule_id(rule_id):
        raise PreventionProposalError(
            "Invalid rule_id: must match ^[a-z0-9][a-z0-9-]{0,63}$."
        )
    if record.verification_status not in (VerificationStatus.VERIFIED, VerificationStatus.SYNTHETIC):
        raise PreventionProposalError(
            "Cannot propose an enforceable rule from an unverified or hypothesis-only incident."
        )
    if not record.has_verified_evidence():
        raise PreventionProposalError(
            "At least one verified evidence reference is required before proposing a guardrail."
        )

    # Reject unsupported numerical thresholds: caller cannot override without a source.
    if proposed_allocation is not None:
        if isinstance(proposed_allocation, bool) or not isinstance(proposed_allocation, int) or proposed_allocation <= 0:
            raise PreventionProposalError("proposed_allocation must be a positive integer.")
        source_text = (allocation_source or "").strip()
        if not source_text:
            raise PreventionProposalError(
                "Unsupported numerical threshold rejected: allocation_source is required for proposed_allocation."
            )
        final_alloc = proposed_allocation
        final_source = source_text
    elif record.verified_allocation is not None and record.verified_allocation_source:
        final_alloc = record.verified_allocation
        final_source = record.verified_allocation_source
    else:
        raise PreventionProposalError(
            "Insufficient evidence: no verified connection allocation or sourced threshold provided."
        )

    verified_ref = next(r for r in record.evidence_references if r.verified)
    draft = build_draft(
        rule_id=rule_id,
        version=version,
        incident={
            "id": record.incident_id,
            "title": record.title,
            "resolved_at": record.resolved_at.isoformat() if record.resolved_at else None,
            "url": record.provenance.source_url,
        },
        evidence_reference=verified_ref.ref_id,
        evidence_quote=verified_ref.summary,
        target={
            "namespace": record.environment,
            "deployment": record.service,
            "container": record.service,
        },
        allocation_connections=final_alloc,
        allocation_source=final_source,
        manifests=manifests,
    )

    problems = validate_rule(draft)
    if problems:
        raise PreventionProposalError(
            "Draft guardrail failed schema validation: " + "; ".join(p["message"] for p in problems)
        )

    rollback_cmd = (
        f"git revert --no-commit HEAD && python tools/dejavu_guardrail.py check "
        f"--rules .dejavu/rules --rule {rule_id} --version {previous_version} --head ."
        if previous_version
        else f"git rm .dejavu/rules/{rule_id}.v{version}.json"
    )
    audit = {
        "requested_by": requested_by,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest": _evidence_digest(record),
        "previous_version": previous_version,
        "requires_human_review": True,
        "auto_deploy": False,
        "rollback_command": rollback_cmd,
    }
    return {"draft_rule": draft, "audit": audit, "problems": []}
