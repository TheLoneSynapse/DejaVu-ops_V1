# Extension Development Guide

DejaVu Ops supports **explicitly registered, reviewed local extensions** only. There is **no** automatic plugin discovery, entry-point loading, dynamic import execution, or remote plugin fetching.

## Available Contracts (`dejavu_ops.extensions`)

| Protocol | Required Attributes / Methods | Security Wrapper Applied |
| --- | --- | --- |
| `IncidentSource` | `name: str`, `fetch_incidents() -> Sequence[IncidentMemoryRecord]` | Records validated via `IncidentMemoryRecord` |
| `MemoryStoreAdapter` | `name: str`, `save(record)`, `get(id)`, `list_by_scope(service, env)` | Schema validated at SDK boundary |
| `RetrievalStrategy` | `name: str`, `retrieve(query, corpus) -> RetrievalResult` | `_ScopeGuardedRetriever` filters inputs & strips foreign outputs, forces `advisory_only=True` |
| `AIProvider` | `name: str`, `complete_text(...)`, `embed_text(...)` | Server-side credentials, deadlines, cancellation |
| `GuardrailEvaluator` | `rule_class: str`, `validate(rule) -> list[dict]`, `evaluate(rule, *, path, content) -> dict` | `GuardrailRegistry` downgrades draft/unreviewed rules to `NEEDS_REVIEW` |
| `NotificationAdapter` | `name: str`, `send(event: dict) -> dict` | `_RedactingNotificationAdapter` recursively scrubs secrets |

## Registration Rules

1. Every extension name / `rule_class` must match `^[a-z][a-z0-9_-]{1,63}$`.
2. Registration **fails** unless `reviewed=True` is passed explicitly.
3. Custom extensions must be pure, deterministic (for guardrails), and never mutate production infrastructure or bypass human review.

See runnable examples:
- [examples/02_custom_incident_source.py](examples/02_custom_incident_source.py)
- [examples/03_custom_retrieval_adapter.py](examples/03_custom_retrieval_adapter.py)
- [examples/04_custom_guardrail.py](examples/04_custom_guardrail.py)
