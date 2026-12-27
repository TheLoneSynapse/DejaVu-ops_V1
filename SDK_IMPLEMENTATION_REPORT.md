# SDK Implementation Report — Phase 4

**Date:** 2026-12-27  
**Branch:** `engineering/security-hardening`  
**Package:** `dejavu_ops` (`1.0.0`)

---

## Implemented Components

### 1. Public Python API (`dejavu_ops/__init__.py`)

Exports a focused, typed API with zero duplicated retrieval or guardrail logic:

- **Client & local store:** `DejaVuClient`, `LocalJsonMemoryStore`, `__version__` (`"1.0.0"`)
- **Core domain types (re-exported unchanged):** `IncidentMemoryRecord`, `IncidentProvenance`, `EvidenceReference`, `EvidenceRecommendation`, `RemediationRecord`, `RemediationStatus`, `RetrievalQuery`, `VerificationStatus`, `AdaptiveRetriever`, `FeedbackEntry`, `FeedbackLedger`, `RetrievalResult`
- **Guardrail helpers & registry:** `GuardrailRegistry`, `DbPoolEvaluator`, `ResourceLimitsEvaluator`, `ConfigThresholdEvaluator`, `DeclarativePolicyEvaluator`, `validate_rule`, `evaluate`, `propose_guardrail_from_memory`, `VERDICT_PASS`, `VERDICT_FAIL`, `VERDICT_REVIEW`
- **Extension contracts & registry:** `ExtensionRegistry`, `IncidentSource`, `MemoryStoreAdapter`, `RetrievalStrategy`, `GuardrailEvaluator`, `NotificationAdapter`
- **Typed error hierarchy:** `DejaVuError`, `ExtensionError`, `AuthorizationError`, `ScopeIsolationError`, `EvidenceRequiredError`, plus re-exported `RuleError`, `PreventionProposalError`, `FeedbackStorageError`

### 2. Client & Durable Local Store (`dejavu_ops/client.py`)

- `LocalJsonMemoryStore` implements `MemoryStoreAdapter` with optional file persistence using `tempfile.mkstemp` → `flush` + `os.fsync` → `os.replace` atomic writes and strict `(service, environment)` filtering in `list_by_scope()`.
- `DejaVuClient` provides:
  - `register_incident(record)` — validates into `IncidentMemoryRecord` and persists via `memory_store`.
  - `import_from_source(source_name)` — imports validated records from a registered `IncidentSource`.
  - `retrieve(query, retriever_name=None)` — passes scope-filtered corpus to `AdaptiveRetriever` or a registered `_ScopeGuardedRetriever`.
  - `inspect_evidence(incident_id, service=..., environment=...)` — enforces `ScopeIsolationError` on mismatch and separates `verified_root_cause` from `model_hypotheses`.
  - `submit_feedback(...)` / `revert_feedback(feedback_id, admin_authorized=...)` — delegates to durable `FeedbackLedger`, enforces scope matching and explicit `admin_authorized=True` (`AuthorizationError` otherwise).
  - `propose_guardrail(...)` — wraps `propose_guardrail_from_memory` and translates `PreventionProposalError` to `EvidenceRequiredError`; generated rules stay `status="draft"` pending human review.
  - `evaluate_guardrail(rule, path=..., content=...)` — delegates to `GuardrailRegistry`.
  - `export_json(payload, output_path=None)` — serializes credential-redacted JSON via `_redact_mapping()`.

### 3. Pluggable Guardrail Registry (`dejavu_ops/guardrails.py`)

| Rule Class | Evaluator | Purpose | Safe Failure Mode |
| --- | --- | --- | --- |
| `k8s-deployment-db-pool` | `DbPoolEvaluator` | Delegates unchanged to `app.guardrails.evaluator.evaluate` (rollout surge connection math) | `NEEDS_REVIEW` |
| `k8s-deployment-resources` | `ResourceLimitsEvaluator` | Requires CPU/memory `requests` & `limits`, optional `constraints.max_memory_mib` | `NEEDS_REVIEW` on unrendered Helm (`{{`/`{%`), bad YAML, missing target |
| `config-threshold` | `ConfigThresholdEvaluator` | Numeric `min`/`max` bounds on dotted keys in YAML/JSON configs | `NEEDS_REVIEW` on missing/non-numeric key or parse error |
| `custom-policy` | `DeclarativePolicyEvaluator` | Declarative `required_keys` and `forbidden_patterns` regex checks (no arbitrary code execution) | `NEEDS_REVIEW` on invalid regex or non-mapping YAML |

All 4 evaluators enforce `_base_rule_problems` (`schema_version == 1`, strict `rule_id`, non-bool integer `version >= 1`, `evidence.{quote,reference}`, `incident.id`, `status`, `review.status`) and emit `auto_deploy: False`. `GuardrailRegistry.evaluate()` post-checks custom evaluators so draft/unreviewed rules can never return `PASS` or `FAIL`.

### 4. Extended Unified CLI (`dejavu_ops/cli.py` + `tools/dejavu_guardrail.py`)

- Existing commands preserved: `check`, `demo`, `notify` (when running in repository checkout).
- New JSON-output toolkit commands (never print secret values): `config-check`, `health`, `ingest`, `retrieve`, `feedback` (`--revert` requires `ADMIN_API_TOKEN` or `--local-admin`), `export`, `eval` (`--suite v1|v2`), `eval-rule` (exit `0`=`PASS`, `1`=`FAIL`, `2`=`NEEDS_REVIEW`/error).
- Console script entry point configured in `pyproject.toml`: `dejavu-guardrail = "dejavu_ops.cli:main"`.
- [.github/workflows/guardrail.yml](.github/workflows/guardrail.yml) updated to archive `dejavu_ops` alongside trusted code from the base branch.

### 5. Runnable Offline Examples (`examples/`)

| Example | Demonstrates | Offline Run |
| --- | --- | --- |
| [01_offline_memory.py](examples/01_offline_memory.py) | Ingest, scoped retrieval, advisory evidence JSON | **PASS** |
| [02_custom_incident_source.py](examples/02_custom_incident_source.py) | Reviewed `IncidentSource` registration & import | **PASS** |
| [03_custom_retrieval_adapter.py](examples/03_custom_retrieval_adapter.py) | Reviewed `RetrievalStrategy` + automatic scope stripping | **PASS** |
| [04_custom_guardrail.py](examples/04_custom_guardrail.py) | `k8s-deployment-resources` `FAIL`/`PASS` evaluation | **PASS** |
| [05_feedback_persistence.py](examples/05_feedback_persistence.py) | Durable feedback across restarts + authorized revert | **PASS** |
| [06_optional_provider_config.py](examples/06_optional_provider_config.py) | Optional provider selection falling back to offline deterministic | **PASS** |
| [07_ci_integration.md](examples/07_ci_integration.md) | GitHub Actions snippet using `dejavu-guardrail` | Documented |

### 6. Developer Documentation

Created: [QUICKSTART.md](QUICKSTART.md), [SDK_REFERENCE.md](SDK_REFERENCE.md), [CLI_REFERENCE.md](CLI_REFERENCE.md), [EXTENSION_DEVELOPMENT.md](EXTENSION_DEVELOPMENT.md), [CONTRIBUTING.md](CONTRIBUTING.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

---

## Packaging (`pyproject.toml`)

- Updated to PEP 639 license metadata (`license = "MIT"`, `license-files = ["LICENSE"]`), resolving the setuptools>=77 `BuildBackendWarning`.
- Explicit allowlist (`include-package-data = false`, `packages = ["dejavu_ops", "app", "app.guardrails", "app.models", "app.services"]`).
- Wheel rebuilt cleanly: `dejavu_ops-1.0.0-py3-none-any.whl` (`141,682` bytes, `48` entries, `0` forbidden entries). See [CONSUMER_VERIFICATION.md](CONSUMER_VERIFICATION.md).

---

## Known Limitations

- `GuardrailRegistry` supports declarative rule extensions and in-process reviewed Python evaluators; it does not evaluate arbitrary expressions or execute scripts embedded inside YAML/JSON rule files.
- `LocalJsonMemoryStore` does not yet mirror `FeedbackLedger`'s cross-process `fcntl.flock` lock.
- Standalone wheel installs do not bundle repo-only `evals/` datasets or `tools/dejavu_guardrail.py`; `eval` requires a repo checkout.
