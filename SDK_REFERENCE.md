# Python SDK Reference (`dejavu_ops`)

Public API exported from `dejavu_ops` (`__version__ = "1.0.0"`). Reuses `backend/app` core modules directly with zero duplicated business logic.

## `DejaVuClient`

```python
DejaVuClient(
    *,
    state_dir: Path | str | None = None,
    memory_store: MemoryStoreAdapter | None = None,
    extensions: ExtensionRegistry | None = None,
    guardrails: GuardrailRegistry | None = None,
)
```

- When `state_dir` is omitted, operates purely in memory (credential-free offline mode).
- When `state_dir` is provided, persists records to `<state_dir>/incident_memory.json` and feedback to `<state_dir>/feedback_ledger.json` (atomic writes + `fcntl.flock`).

| Method | Purpose | Security / Contract Guarantee |
| --- | --- | --- |
| `register_incident(record)` | Validate & store `IncidentMemoryRecord` | Enforces schema, separates facts from `model_hypotheses` |
| `import_from_source(source_name)` | Pull records from a registered `IncidentSource` | Requires prior `reviewed=True` registration |
| `retrieve(query, *, retriever_name=None)` | Scoped multi-signal retrieval | Hard `(service, environment)` gate; abstains below threshold |
| `inspect_evidence(incident_id, *, service, environment)` | Return full evidence & provenance | Raises `ScopeIsolationError` on scope mismatch |
| `submit_feedback(incident_id, actor_id, service, environment, vote, action_outcome)` | Record bounded feedback | Duplicate-safe, scope-isolated, clamped `[-0.25, +0.25]` |
| `revert_feedback(feedback_id, *, admin_authorized=False)` | Reverse feedback entry | Raises `AuthorizationError` unless `admin_authorized=True` |
| `propose_guardrail(incident_id, *, rule_id, manifests, ...)` | Draft rule from verified memory | Raises `EvidenceRequiredError` if unverified or unsourced threshold; never `status="active"` |
| `evaluate_guardrail(rule, *, path, content)` | Evaluate via `GuardrailRegistry` | Draft/unreviewed rules downgraded to `NEEDS_REVIEW` |
| `export_json(payload, output_path=None)` | Structured JSON export | Recursively redacts credential-like strings |

## Typed Errors

- `DejaVuError` — base exception
- `AuthorizationError` — missing privileged authorization
- `ScopeIsolationError` — cross-service or cross-environment access attempt
- `EvidenceRequiredError` — insufficient verified evidence or unsourced threshold
- `ExtensionError` — unreviewed extension, bad name, or invalid protocol
- `FeedbackStorageError` — corrupted/unwritable durable feedback ledger
- `RuleError` — invalid rule ID, traversal, symlink escape, or version collision

## Core Models & Registries

- `IncidentMemoryRecord`, `EvidenceReference`, `RemediationRecord`, `IncidentProvenance`, `RetrievalQuery`, `EvidenceRecommendation`
- `FeedbackLedger`, `FeedbackEntry`, `AdaptiveRetriever`, `RetrievalResult`
- `ExtensionRegistry`, `GuardrailRegistry`
- Built-in guardrail evaluators: `DbPoolEvaluator`, `ResourceLimitsEvaluator`, `ConfigThresholdEvaluator`, `DeclarativePolicyEvaluator`
