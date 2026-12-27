# Quickstart — DejaVu Ops Toolkit

Get started in under 2 minutes with **zero external credentials, zero paid APIs, and zero Docker setup**.

## 1. Install Locally

From the repository root (Python 3.11+):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Optional extras:
```bash
python -m pip install -r backend/requirements/base.txt  # source checkout application
python -m pip install -e ".[gemini]"     # google-genai provider SDK
python -m pip install -e ".[hindsight]"  # Hindsight agent memory client
python -m pip install -e ".[slack]"      # Async Slack Socket Mode sidecar
python -m pip install -e ".[privacy]"    # Presidio PII analyzer/anonymizer
python -m pip install -e ".[dev]"        # pytest, ruff, mypy, pip-audit
```

## 2. Diagnostic Check (No Secrets Printed)

```bash
dejavu-guardrail health
dejavu-guardrail config-check
```

## 3. Register an Incident, Retrieve Evidence & Check a Guardrail

```python
from dejavu_ops import DejaVuClient

client = DejaVuClient(state_dir=".dejavu/state")
client.register_incident({
    "incident_id": "inc-001",
    "title": "Checkout DB pool exhaustion during rollout",
    "service": "checkout-api",
    "environment": "prod",
    "symptoms": ["HTTP 504", "connection pool exhausted"],
    "error_signatures": ["http_504", "connection_pool_exhausted", "db_pool_size"],
    "technology_tags": ["postgresql", "kubernetes"],
    "verified_root_cause": "17 pods x DB_POOL_SIZE=15 exceeded 160 reserved connections",
    "remediation_actions": [{"action": "Lower DB_POOL_SIZE to 9", "status": "succeeded", "verified": True}],
    "recovery_outcome": "Error rate returned to 0.2%",
    "evidence_references": [{"ref_id": "ev-1", "kind": "yaml", "summary": "17 x 15 = 255 > 160", "verified": True}],
    "verified_allocation": 160,
    "verified_allocation_source": "capacity review 2026-03-10",
    "verification_status": "verified",
})

result = client.retrieve({
    "service": "checkout-api",
    "environment": "prod",
    "query_text": "HTTP 504 connection pool exhausted DB_POOL_SIZE=15",
})
print(client.export_json([r.model_dump(mode="json") for r in result.recommendations]))
```

## 4. Evaluate a Kubernetes Deployment Guardrail

```bash
python3 tools/dejavu_guardrail.py check --rules .dejavu/rules --rule checkout-db-pool-budget --head .
python3 tools/dejavu_guardrail.py demo --rules .dejavu/rules
```

## 5. Run the Runnable Examples

```bash
PYTHONPATH=.:backend python examples/01_offline_memory.py
PYTHONPATH=.:backend python examples/04_custom_guardrail.py
PYTHONPATH=.:backend python examples/05_feedback_persistence.py
```
