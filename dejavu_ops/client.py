"""High-level typed Python SDK client wrapping existing DejaVu Ops core logic.

Credential-free deterministic offline operation by default.
Reuses `IncidentMemoryRecord`, `AdaptiveRetriever`, `FeedbackLedger`,
`propose_guardrail_from_memory`, and `GuardrailRegistry` with ZERO duplicated
retrieval or guardrail business logic.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Literal, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

from app.guardrails.prevention import PreventionProposalError, propose_guardrail_from_memory
from app.models.incident_memory import IncidentMemoryRecord, RetrievalQuery
from app.services.adaptive_retrieval import (
    AdaptiveRetriever,
    FeedbackEntry,
    FeedbackLedger,
    RetrievalResult,
)

from .extensions import (
    AuthorizationError,
    EvidenceRequiredError,
    ExtensionRegistry,
    MemoryStoreAdapter,
    ScopeIsolationError,
    _redact_mapping,
)
from .guardrails import GuardrailRegistry


class LocalJsonMemoryStore:
    """Credential-free durable local JSON MemoryStoreAdapter with thread and file locking."""

    name = "local-json"

    def __init__(self, path: Optional[Path] = None):
        self._path = Path(path) if path else None
        self._lock = threading.RLock()
        self._records: Dict[str, IncidentMemoryRecord] = {}
        if self._path and self._path.exists():
            with self._file_lock(exclusive=False):
                self._records = self._read_disk_records()

    @contextmanager
    def _file_lock(self, *, exclusive: bool) -> Iterator[None]:
        if self._path is None or fcntl is None:
            yield
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self._path.with_suffix(self._path.suffix + ".lock")
        with open(lock_path, "a+", encoding="utf-8") as lock_fh:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(lock_fh.fileno(), mode)
            try:
                yield
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def _read_disk_records(self) -> Dict[str, IncidentMemoryRecord]:
        if self._path is None or not self._path.exists():
            return {}
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        return {
            item["incident_id"]: IncidentMemoryRecord(**item)
            for item in raw.get("records", [])
        }

    def save(self, record: IncidentMemoryRecord) -> None:
        self._save(record)

    def save_if_unchanged(
        self, record: IncidentMemoryRecord, expected: Optional[IncidentMemoryRecord]
    ) -> bool:
        """Compare and replace under the same lock that protects the write."""
        return self._save(record, compare=True, expected=expected)

    def _save(
        self, record: IncidentMemoryRecord, *, compare: bool = False,
        expected: Optional[IncidentMemoryRecord] = None,
    ) -> bool:
        with self._lock, self._file_lock(exclusive=True):
            merged = self._read_disk_records() if self._path else self._records
            if compare and merged.get(record.incident_id) != expected:
                return False
            merged[record.incident_id] = record
            if self._path:
                payload = {
                    "schema_version": 1,
                    "records": [r.model_dump(mode="json") for r in merged.values()],
                }
                fd, tmp_name = tempfile.mkstemp(prefix=".dejavu_mem.", suffix=".tmp", dir=str(self._path.parent))
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump(payload, fh, indent=2, sort_keys=True)
                        fh.write("\n")
                        fh.flush()
                        os.fsync(fh.fileno())
                    os.replace(tmp_name, self._path)
                except Exception:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
                    raise
                self._records = merged
            return True

    def get(self, incident_id: str) -> Optional[IncidentMemoryRecord]:
        with self._lock:
            if self._path and self._path.exists():
                with self._file_lock(exclusive=False):
                    self._records = self._read_disk_records()
            return self._records.get(incident_id)

    def list_by_scope(self, service: str, environment: str) -> List[IncidentMemoryRecord]:
        ns, ne = service.strip().lower(), environment.strip().lower()
        with self._lock:
            if self._path and self._path.exists():
                with self._file_lock(exclusive=False):
                    self._records = self._read_disk_records()
            return [r for r in self._records.values() if r.service == ns and r.environment == ne]

    def all_records(self) -> List[IncidentMemoryRecord]:
        with self._lock:
            if self._path and self._path.exists():
                with self._file_lock(exclusive=False):
                    self._records = self._read_disk_records()
            return list(self._records.values())


class DejaVuClient:
    """Public developer SDK facade for offline or persisted incident intelligence."""

    def __init__(
        self,
        *,
        state_dir: Optional[Path | str] = None,
        memory_store: Optional[MemoryStoreAdapter] = None,
        extensions: Optional[ExtensionRegistry] = None,
        guardrails: Optional[GuardrailRegistry] = None,
    ) -> None:
        base = Path(state_dir) if state_dir else None
        self.state_dir = base
        self.memory_store: MemoryStoreAdapter = memory_store or LocalJsonMemoryStore(
            base / "incident_memory.json" if base else None
        )
        self.feedback = FeedbackLedger(
            storage_path=(base / "feedback_ledger.json" if base else None)
        )
        self.retriever = AdaptiveRetriever(self.feedback)
        self.extensions = extensions or ExtensionRegistry()
        self.guardrails = guardrails or GuardrailRegistry()

    def register_incident(self, record: IncidentMemoryRecord | dict) -> IncidentMemoryRecord:
        validated = record if isinstance(record, IncidentMemoryRecord) else IncidentMemoryRecord(**record)
        self.memory_store.save(validated)
        return validated

    def import_from_source(self, source_name: str) -> List[IncidentMemoryRecord]:
        source = self.extensions.sources.get(source_name.strip().lower())
        if source is None:
            raise KeyError(f"Incident source {source_name!r} is not registered.")
        saved = []
        for rec in source.fetch_incidents():
            saved.append(self.register_incident(rec))
        return saved

    def retrieve(
        self,
        query: RetrievalQuery | dict,
        *,
        retriever_name: Optional[str] = None,
    ) -> RetrievalResult:
        q = query if isinstance(query, RetrievalQuery) else RetrievalQuery(**query)
        corpus = self.memory_store.list_by_scope(q.service, q.environment)
        if retriever_name:
            strategy = self.extensions.retrievers.get(retriever_name.strip().lower())
            if strategy is None:
                raise KeyError(f"Retrieval strategy {retriever_name!r} is not registered.")
            return strategy.retrieve(q, corpus)
        return self.retriever.retrieve(q, corpus)

    def inspect_evidence(self, incident_id: str, *, service: str, environment: str) -> Dict[str, Any]:
        rec = self.memory_store.get(incident_id)
        if rec is None:
            raise KeyError(f"Incident {incident_id!r} not found.")
        if rec.service != service.strip().lower() or rec.environment != environment.strip().lower():
            raise ScopeIsolationError(
                f"Access denied: incident {incident_id!r} does not belong to {service}/{environment}."
            )
        return {
            "incident_id": rec.incident_id,
            "title": rec.title,
            "service": rec.service,
            "environment": rec.environment,
            "verification_status": rec.verification_status.value,
            "verified_root_cause": rec.verified_root_cause,
            "model_hypotheses": list(rec.model_hypotheses),
            "evidence_availability": rec.evidence_availability(),
            "evidence_references": [r.model_dump(mode="json") for r in rec.evidence_references],
            "remediation_actions": [a.model_dump(mode="json") for a in rec.remediation_actions],
            "provenance": rec.provenance.model_dump(mode="json"),
        }

    def submit_feedback(
        self,
        *,
        incident_id: str,
        actor_id: str,
        service: str,
        environment: str,
        vote: Literal["useful", "irrelevant"],
        action_outcome: Literal["succeeded", "unverified", "failed"] = "unverified",
    ) -> tuple[FeedbackEntry, bool]:
        rec = self.memory_store.get(incident_id)
        if rec is not None and (
            rec.service != service.strip().lower() or rec.environment != environment.strip().lower()
        ):
            raise ScopeIsolationError(
                f"Cannot record feedback for {incident_id!r} under {service}/{environment}."
            )
        return self.feedback.record(
            incident_id=incident_id,
            actor_id=actor_id,
            service=service,
            environment=environment,
            vote=vote,
            action_outcome=action_outcome,
        )

    def revert_feedback(self, feedback_id: str, *, admin_authorized: bool = False) -> bool:
        if not admin_authorized:
            raise AuthorizationError("Reverting feedback requires explicit admin_authorized=True.")
        return self.feedback.revert(feedback_id)

    def propose_guardrail(
        self,
        incident_id: str,
        *,
        rule_id: str,
        version: int = 1,
        manifests: List[str],
        proposed_allocation: Optional[int] = None,
        allocation_source: Optional[str] = None,
        previous_version: Optional[int] = None,
        requested_by: str = "developer",
    ) -> Dict[str, Any]:
        rec = self.memory_store.get(incident_id)
        if rec is None:
            raise KeyError(f"Incident {incident_id!r} not found.")
        try:
            return propose_guardrail_from_memory(
                rec,
                rule_id=rule_id,
                version=version,
                manifests=manifests,
                proposed_allocation=proposed_allocation,
                allocation_source=allocation_source,
                previous_version=previous_version,
                requested_by=requested_by,
            )
        except PreventionProposalError as exc:
            raise EvidenceRequiredError(str(exc)) from exc

    def evaluate_guardrail(self, rule: dict, *, path: str, content: str) -> dict:
        return self.guardrails.evaluate(rule, path=path, content=content)

    def export_json(self, payload: Any, output_path: Optional[Path | str] = None) -> str:
        """Export structured result as credential-redacted JSON."""
        raw = payload.model_dump(mode="json") if hasattr(payload, "model_dump") else payload
        safe = _redact_mapping(raw)
        rendered = json.dumps(safe, indent=2, sort_keys=True) + "\n"
        if output_path is not None:
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(rendered, encoding="utf-8")
        return rendered
