# Extension Security Model — DejaVu Ops

**Date:** 2026-12-27  
**Branch:** `engineering/security-hardening`  
**Enforced in:** [dejavu_ops/extensions.py](dejavu_ops/extensions.py), [dejavu_ops/guardrails.py](dejavu_ops/guardrails.py), [dejavu_ops/client.py](dejavu_ops/client.py)

---

## Security Design Principles

1. **No implicit or untrusted plugin loading.** There is no `importlib.metadata` entry-point scanning, no dynamic module import from config strings, no filesystem plugin directory auto-loading, and no remote plugin fetching or execution.
2. **Explicit human review flag.** Every registration method on `ExtensionRegistry` and `GuardrailRegistry.register()` defaults to `reviewed=False` and raises `ExtensionError` unless the caller explicitly passes `reviewed=True`.
3. **Strict identifier validation.** Extension names and custom rule class identifiers must match `^[a-z][a-z0-9_-]{1,63}$` (preventing path traversal, whitespace/control tricks, or ambiguous aliases).
4. **Structural protocol verification.** Registrations check `@runtime_checkable` `Protocol` conformance (`IncidentSource`, `MemoryStoreAdapter`, `RetrievalStrategy`, `GuardrailEvaluator`, `NotificationAdapter`) or required callables (`AIProvider`: `complete_text`, `embed_text`) before inserting into the registry.

---

## Invariants That Extensions Cannot Bypass

| Invariant | Enforcement Mechanism | Regression Test |
| --- | --- | --- |
| **Hard `(service, environment)` isolation** | `_ScopeGuardedRetriever` filters `corpus` *before* calling the extension and re-filters returned `recommendations` *after* it returns. `inspect_evidence()` and `submit_feedback()` raise `ScopeIsolationError` on scope mismatch. | `test_extension_registry_enforces_review_scope_and_redaction`, `test_sdk_lifecycle_persistence_and_invariants` |
| **Advisory-only recommendations** | `_ScopeGuardedRetriever` unconditionally resets `rec.advisory_only = True` and `rec.requires_human_approval = True` on every returned recommendation. | Code-enforced in `extensions.py` |
| **Draft/unreviewed guardrail downgrade** | `GuardrailRegistry.evaluate()` post-checks the evaluator result: if `status != "active"` or `review.status != "reviewed"`, any `PASS`/`FAIL` verdict is overwritten to `NEEDS_REVIEW` with `auto_deploy: False`. | `test_pluggable_guardrail_classes_and_draft_gate` |
| **Mandatory evidence for proposals** | `DejaVuClient.propose_guardrail()` wraps `propose_guardrail_from_memory()` and raises `EvidenceRequiredError` for unverified incidents or missing verified allocation; generated proposals remain `status="draft"`. | `test_sdk_lifecycle_persistence_and_invariants` |
| **Explicit authorization for feedback reversal** | `DejaVuClient.revert_feedback()` raises `AuthorizationError` unless `admin_authorized=True`. CLI `feedback --revert` requires `ADMIN_API_TOKEN` or explicit `--local-admin`. | `test_sdk_lifecycle_persistence_and_invariants`, `test_cli_toolkit_subcommands_never_print_secrets` |
| **Credential redaction on egress** | `_RedactingNotificationAdapter` and `DejaVuClient.export_json()` pass payloads recursively through `_redact_mapping()` (scrubs `Bearer`, `AKIA`/`ASIA`, `gh[pousr]_`, `xox[abprs]-`, `sk-`, and `password`/`passwd`/`secret`/`api_key`/`access_token` assignments). | `test_extension_registry_enforces_review_scope_and_redaction`, `test_cli_toolkit_subcommands_never_print_secrets` |
| **Safe YAML parsing** | All YAML evaluators use `_StrictLoader` (`yaml.SafeLoader` subclass rejecting duplicate keys / unsafe tags), preventing arbitrary Python object deserialization. | `guardrails/manifest.py`, `dejavu_ops/guardrails.py` |
| **Zero autonomous infra changes** | Every guardrail evaluator returns `auto_deploy: False`; no evaluator writes Kubernetes manifests, calls `kubectl`, or mutates cloud/database resources. | Code-enforced across all 4 evaluators |

---

## Threat & Residual Risk Matrix

| Threat | Mitigation | Residual Risk |
| --- | --- | --- |
| Malicious plugin loaded silently via `pip` entry points or YAML path | Eliminated — explicit Python object registration + `reviewed=True` only | None for auto-loading |
| Buggy custom retriever leaks staging incident into prod query | `_ScopeGuardedRetriever` pre-filters inputs and post-filters outputs | Custom retriever could still observe records *within* the same `(service, environment)` |
| Unreviewed custom guardrail auto-blocks or auto-passes prod deploy | `GuardrailRegistry.evaluate()` forces `NEEDS_REVIEW` + `auto_deploy: False` | Caller must still check exit code `2` (`NEEDS_REVIEW`) as non-pass in CI |
| Secret accidentally echoed by custom notifier or `export_json()` | `_redact_mapping()` scrubs common credential patterns recursively | Pattern-based redaction cannot guarantee catching arbitrary proprietary token formats |
| Malicious code inside an *approved* in-process Python extension | Trust boundary is Python code review (`reviewed=True`) | **Accepted inherent risk:** any in-process Python object passed with `reviewed=True` runs with host process privileges. Do not register untrusted code. |
| ReDoS in `custom-policy` regex rules | Rule files are reviewed & committed under version control (`_base_rule_problems` + `review.status == "reviewed"`) | Avoid untrusted regex inputs; consider timeout/RE2 if multi-tenant rule authoring is ever added |
| `GuardrailRegistry.register()` name validation | Notice: `GuardrailRegistry.register()` checks `reviewed=True` and `isinstance(evaluator, GuardrailEvaluator)`; unlike `ExtensionRegistry.register_guardrail()`, it does not currently enforce `_EXT_NAME_RE` on `evaluator.rule_class`. | **Low** (documenting as minor follow-up to unify regex validation) |

---

## Review Checklist for New Extensions

Before passing `reviewed=True`:
1. Confirm no outbound network calls occur unexpectedly, or that endpoints enforce HTTPS and timeouts.
2. Confirm no secrets are logged, embedded in exceptions, or written to exported JSON.
3. Confirm no subprocess execution, `eval`/`exec`, or unconstrained filesystem writes occur outside explicit paths.
4. Confirm unit tests verify failure handling (`NEEDS_REVIEW`, `ExtensionError`, empty scope) offline.
