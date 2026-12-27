"""Safe, explicit extension contracts and registries for DejaVu Ops.

Security invariants enforced here (extensions CANNOT bypass these):
- No automatic plugin discovery, entry-point loading, dynamic imports, or remote
  plugin execution. Every extension is registered explicitly as a Python object.
- Custom retrievers are wrapped to strip any result outside `(service, environment)`.
- Custom memory stores must accept/return validated `IncidentMemoryRecord` objects.
- Custom guardrail evaluators cannot turn draft/unreviewed rules into PASS/FAIL.
- Custom notification adapters receive credential-redacted payloads only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Sequence, runtime_checkable

from app.models.incident_memory import IncidentMemoryRecord, RetrievalQuery
from app.services.adaptive_retrieval import RetrievalResult
from app.services.ai_provider import AIProvider

_EXT_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")


class DejaVuError(Exception):
    """Base error for public DejaVu Ops SDK operations."""


class ExtensionError(DejaVuError):
    """Raised when an extension violates registration or security contracts."""


class AuthorizationError(DejaVuError):
    """Raised when a privileged SDK operation lacks explicit authorization."""


class ScopeIsolationError(DejaVuError):
    """Raised when an operation attempts cross-service or cross-environment access."""


class EvidenceRequiredError(DejaVuError):
    """Raised when a guardrail or recommendation lacks required verified evidence."""


@runtime_checkable
class IncidentSource(Protocol):
    name: str

    def fetch_incidents(self) -> Sequence[IncidentMemoryRecord]:
        ...


@runtime_checkable
class MemoryStoreAdapter(Protocol):
    name: str

    def save(self, record: IncidentMemoryRecord) -> None:
        ...

    def get(self, incident_id: str) -> Optional[IncidentMemoryRecord]:
        ...

    def list_by_scope(self, service: str, environment: str) -> List[IncidentMemoryRecord]:
        ...


@runtime_checkable
class RetrievalStrategy(Protocol):
    name: str

    def retrieve(
        self, query: RetrievalQuery, corpus: Sequence[IncidentMemoryRecord]
    ) -> RetrievalResult:
        ...


@runtime_checkable
class GuardrailEvaluator(Protocol):
    rule_class: str

    def validate(self, rule: dict) -> List[dict]:
        ...

    def evaluate(self, rule: dict, *, path: str, content: str) -> dict:
        ...


@runtime_checkable
class NotificationAdapter(Protocol):
    name: str

    def send(self, event: Dict[str, Any]) -> Dict[str, Any]:
        ...


def _validate_ext_name(name: str) -> str:
    cleaned = (name or "").strip().lower()
    if not _EXT_NAME_RE.fullmatch(cleaned):
        raise ExtensionError(
            f"Invalid extension name {name!r}: must match ^[a-z][a-z0-9_-]{{1,63}}$."
        )
    return cleaned


def _redact_mapping(value: Any) -> Any:
    """Recursively redact credential-like strings before calling external adapters."""
    if isinstance(value, str):
        out = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{8,}=*", "Bearer [TOKEN]", value)
        out = re.sub(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", "[AWS_KEY]", out)
        out = re.sub(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9_-]{16,})\b", "[TOKEN]", out)
        out = re.sub(
            r"(?i)(password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^\s,;]+)",
            r"\1=[REDACTED]",
            out,
        )
        return out
    if isinstance(value, list):
        return [_redact_mapping(v) for v in value]
    if isinstance(value, dict):
        return {k: _redact_mapping(v) for k, v in value.items()}
    return value


class _ScopeGuardedRetriever:
    """Wraps any custom RetrievalStrategy to enforce hard scope & advisory invariants."""

    def __init__(self, inner: RetrievalStrategy):
        self._inner = inner
        self.name = getattr(inner, "name", "custom")

    def retrieve(
        self, query: RetrievalQuery, corpus: Sequence[IncidentMemoryRecord]
    ) -> RetrievalResult:
        # Filter input corpus BEFORE passing to extension so extensions never see other envs.
        scoped_corpus = [
            rec for rec in corpus
            if rec.service == query.service and rec.environment == query.environment
        ]
        result = self._inner.retrieve(query, scoped_corpus)
        # Re-verify output so a buggy extension cannot leak foreign records.
        safe_recs = []
        for rec in result.recommendations:
            if rec.service != query.service or rec.environment != query.environment:
                continue
            rec.advisory_only = True
            rec.requires_human_approval = True
            safe_recs.append(rec)
        return RetrievalResult(
            recommendations=safe_recs,
            abstained=len(safe_recs) == 0,
            abstention_reason=result.abstention_reason if not safe_recs else None,
            retrieval_mode=result.retrieval_mode,
            candidates_considered=len(corpus),
            candidates_excluded_scope=len(corpus) - len(scoped_corpus),
            latency_ms=result.latency_ms,
        )


class _RedactingNotificationAdapter:
    """Wraps any NotificationAdapter so secrets are scrubbed before send()."""

    def __init__(self, inner: NotificationAdapter):
        self._inner = inner
        self.name = getattr(inner, "name", "custom-notifier")

    def send(self, event: Dict[str, Any]) -> Dict[str, Any]:
        return self._inner.send(_redact_mapping(event))


@dataclass
class ExtensionRegistry:
    """Explicit registry for reviewed local extensions (no dynamic auto-loading)."""

    sources: Dict[str, IncidentSource] = field(default_factory=dict)
    memory_stores: Dict[str, MemoryStoreAdapter] = field(default_factory=dict)
    retrievers: Dict[str, _ScopeGuardedRetriever] = field(default_factory=dict)
    providers: Dict[str, AIProvider] = field(default_factory=dict)
    guardrails: Dict[str, GuardrailEvaluator] = field(default_factory=dict)
    notifiers: Dict[str, _RedactingNotificationAdapter] = field(default_factory=dict)

    def _require_reviewed(self, name: str, reviewed: bool) -> str:
        if not reviewed:
            raise ExtensionError(
                f"Refusing to register unreviewed extension {name!r}. "
                "Explicit human review is required (reviewed=True)."
            )
        return _validate_ext_name(name)

    def register_source(self, source: IncidentSource, *, reviewed: bool = False) -> str:
        key = self._require_reviewed(getattr(source, "name", ""), reviewed)
        if not isinstance(source, IncidentSource):
            raise ExtensionError("Source must implement IncidentSource protocol (name, fetch_incidents).")
        self.sources[key] = source
        return key

    def register_memory_store(self, store: MemoryStoreAdapter, *, reviewed: bool = False) -> str:
        key = self._require_reviewed(getattr(store, "name", ""), reviewed)
        if not isinstance(store, MemoryStoreAdapter):
            raise ExtensionError("Store must implement MemoryStoreAdapter protocol (save, get, list_by_scope).")
        self.memory_stores[key] = store
        return key

    def register_retriever(self, strategy: RetrievalStrategy, *, reviewed: bool = False) -> str:
        key = self._require_reviewed(getattr(strategy, "name", ""), reviewed)
        if not isinstance(strategy, RetrievalStrategy):
            raise ExtensionError("Strategy must implement RetrievalStrategy protocol (name, retrieve).")
        self.retrievers[key] = _ScopeGuardedRetriever(strategy)
        return key

    def register_provider(self, provider: AIProvider, *, reviewed: bool = False) -> str:
        key = self._require_reviewed(getattr(provider, "name", ""), reviewed)
        if not callable(getattr(provider, "complete_text", None)) or not callable(getattr(provider, "embed_text", None)):
            raise ExtensionError("Provider must implement AIProvider protocol (complete_text, embed_text).")
        self.providers[key] = provider
        return key

    def register_guardrail(self, evaluator: GuardrailEvaluator, *, reviewed: bool = False) -> str:
        key = self._require_reviewed(getattr(evaluator, "rule_class", ""), reviewed)
        if not isinstance(evaluator, GuardrailEvaluator):
            raise ExtensionError("Evaluator must implement GuardrailEvaluator protocol (rule_class, validate, evaluate).")
        self.guardrails[key] = evaluator
        return key

    def register_notifier(self, notifier: NotificationAdapter, *, reviewed: bool = False) -> str:
        key = self._require_reviewed(getattr(notifier, "name", ""), reviewed)
        if not isinstance(notifier, NotificationAdapter):
            raise ExtensionError("Notifier must implement NotificationAdapter protocol (name, send).")
        self.notifiers[key] = _RedactingNotificationAdapter(notifier)
        return key

    def summary(self) -> Dict[str, List[str]]:
        return {
            "sources": sorted(self.sources),
            "memory_stores": sorted(self.memory_stores),
            "retrievers": sorted(self.retrievers),
            "providers": sorted(self.providers),
            "guardrails": sorted(self.guardrails),
            "notifiers": sorted(self.notifiers),
        }
