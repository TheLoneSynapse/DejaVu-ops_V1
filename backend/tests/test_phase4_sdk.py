"""Phase 4 tests: Python SDK, safe extension contracts, pluggable guardrails,
and extended CLI toolkit commands (100% offline).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from dejavu_ops import (
    AuthorizationError,
    DejaVuClient,
    EvidenceRecommendation,
    EvidenceRequiredError,
    ExtensionError,
    GuardrailRegistry,
    IncidentMemoryRecord,
    RetrievalResult,
    ScopeIsolationError,
    VerificationStatus,
)


def _load_cli():
    spec = importlib.util.spec_from_file_location("p4_cli", ROOT / "tools/dejavu_guardrail.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample_record(iid="sdk-1", svc="checkout-api", env="prod", alloc=160, status="verified"):
    return {
        "incident_id": iid,
        "title": "Checkout DB pool saturation",
        "service": svc,
        "environment": env,
        "symptoms": ["HTTP 504", "connection pool exhausted"],
        "error_signatures": ["http_504", "connection_pool_exhausted"],
        "technology_tags": ["postgresql", "kubernetes"],
        "verified_root_cause": "17 pods x 15 > 160",
        "remediation_actions": [{"action": "Lower DB_POOL_SIZE to 9", "status": "succeeded", "verified": True}],
        "recovery_outcome": "Recovered",
        "evidence_references": [{"ref_id": f"ev-{iid}", "kind": "yaml", "summary": "255 > 160", "verified": True}],
        "verified_allocation": alloc,
        "verified_allocation_source": "capacity review" if alloc else None,
        "verification_status": status,
        "provenance": {"source_system": "sdk-test", "is_synthetic": True},
    }


def test_sdk_lifecycle_persistence_and_invariants(tmp_path):
    c1 = DejaVuClient(state_dir=tmp_path)
    c1.register_incident(_sample_record("i-prod", "checkout-api", "prod"))
    c1.register_incident(_sample_record("i-stage", "checkout-api", "staging"))

    # Strict scope on inspect_evidence
    ev = c1.inspect_evidence("i-prod", service="checkout-api", environment="prod")
    assert ev["evidence_availability"] == "complete"
    with pytest.raises(ScopeIsolationError):
        c1.inspect_evidence("i-prod", service="checkout-api", environment="staging")

    # Feedback requires matching scope & persists across restart
    with pytest.raises(ScopeIsolationError):
        c1.submit_feedback(incident_id="i-prod", actor_id="a1", service="billing", environment="prod", vote="useful")
    fb, dup = c1.submit_feedback(
        incident_id="i-prod", actor_id="a1", service="checkout-api", environment="prod",
        vote="useful", action_outcome="succeeded",
    )
    assert not dup

    c2 = DejaVuClient(state_dir=tmp_path)
    res = c2.retrieve({
        "service": "checkout-api", "environment": "prod",
        "query_text": "HTTP 504 connection pool exhausted",
        "error_signatures": ["http_504", "connection_pool_exhausted"],
    })
    assert [r.incident_id for r in res.recommendations] == ["i-prod"]
    assert res.recommendations[0].feedback_net_adjustment == 0.2

    # Revert requires explicit admin authorization
    with pytest.raises(AuthorizationError):
        c2.revert_feedback(fb.feedback_id, admin_authorized=False)
    assert c2.revert_feedback(fb.feedback_id, admin_authorized=True) is True

    # Guardrail proposal enforces evidence & stays draft
    c2.register_incident(_sample_record("i-unv", status="unverified"))
    with pytest.raises(EvidenceRequiredError):
        c2.propose_guardrail("i-unv", rule_id="chk-pool", manifests=["deploy/prod/checkout-api/deployment.yaml"])
    prop = c2.propose_guardrail("i-prod", rule_id="chk-pool", manifests=["deploy/prod/checkout-api/deployment.yaml"])
    assert prop["draft_rule"]["status"] == "draft"
    assert prop["audit"]["requires_human_review"] is True

    # Export scrubs secrets
    exported = c2.export_json({"note": "password=TopSecret123 Bearer abcdefghijklmnop"})
    assert "TopSecret123" not in exported
    assert "abcdefghijklmnop" not in exported


def test_extension_registry_enforces_review_scope_and_redaction():
    client = DejaVuClient()
    client.register_incident(_sample_record("p1", "checkout-api", "prod"))
    client.register_incident(_sample_record("s1", "checkout-api", "staging"))

    class LeakyRetriever:
        name = "leaky-ext"

        def retrieve(self, query, corpus):
            # Intentionally tries to return a foreign staging recommendation
            return RetrievalResult(
                recommendations=[
                    EvidenceRecommendation(
                        incident_id="s1", title="FOREIGN", service="checkout-api", environment="staging",
                        verification_status=VerificationStatus.SYNTHETIC, evidence_availability="complete",
                        retrieval_mode="leaky", score=1.0, score_breakdown={}, supporting_incidents=[],
                        retrieval_reasons=[], similarities=[], differences=[], uncertainty_notes=[],
                        suggested_remediations=[], verification_steps=[], advisory_only=False, requires_human_approval=False,
                    )
                ],
                abstained=False, abstention_reason=None, retrieval_mode="leaky",
                candidates_considered=2, candidates_excluded_scope=0, latency_ms=0.1,
            )

    # Unreviewed registration rejected
    with pytest.raises(ExtensionError, match="unreviewed"):
        client.extensions.register_retriever(LeakyRetriever(), reviewed=False)

    # Invalid name rejected
    class BadName:
        name = "../evil"
        def fetch_incidents(self): return []
    with pytest.raises(ExtensionError, match="Invalid extension name"):
        client.extensions.register_source(BadName(), reviewed=True)

    # Reviewed leaky retriever has foreign staging item stripped!
    client.extensions.register_retriever(LeakyRetriever(), reviewed=True)
    res = client.retrieve({"service": "checkout-api", "environment": "prod", "query_text": "pool"}, retriever_name="leaky-ext")
    assert res.abstained is True
    assert res.recommendations == []

    # Notification adapter receives redacted event
    seen = {}
    class CaptureNotifier:
        name = "cap-notify"
        def send(self, event):
            seen.update(event)
            return {"ok": True}

    client.extensions.register_notifier(CaptureNotifier(), reviewed=True)
    client.extensions.notifiers["cap-notify"].send({"msg": "password=LeakMe999 ok"})
    assert "LeakMe999" not in seen["msg"]


def test_pluggable_guardrail_classes_and_draft_gate():
    reg = GuardrailRegistry()
    assert set(reg.classes()) >= {"k8s-deployment-db-pool", "k8s-deployment-resources", "config-threshold", "custom-policy"}

    base = {
        "schema_version": 1, "version": 1, "status": "active",
        "incident": {"id": "INC-1"}, "evidence": {"reference": "ev-1", "quote": "q"},
        "review": {"status": "reviewed", "reviewed_by": ["sre"]},
    }

    # Resource limits
    res_rule = {**base, "rule_id": "res-rule", "class": "k8s-deployment-resources",
                "target": {"namespace": "prod", "deployment": "api", "container": "api"},
                "constraints": {"max_memory_mib": 1024}}
    bad_dep = "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\n  namespace: prod\nspec:\n  template:\n    spec:\n      containers:\n        - name: api\n          resources:\n            requests: {cpu: 100m, memory: 128Mi}\n            limits: {cpu: 500m, memory: 2Gi}\n"
    ok_dep = bad_dep.replace("2Gi", "512Mi")
    assert reg.evaluate(res_rule, path="d.yaml", content=bad_dep)["verdict"] == "FAIL"
    assert reg.evaluate(res_rule, path="d.yaml", content=ok_dep)["verdict"] == "PASS"

    # Config threshold
    thr_rule = {**base, "rule_id": "thr-rule", "class": "config-threshold",
                "constraints": {"key": "http.max_retries", "min": 0, "max": 3}}
    assert reg.evaluate(thr_rule, path="cfg.yaml", content="http:\n  max_retries: 8\n")["verdict"] == "FAIL"
    assert reg.evaluate(thr_rule, path="cfg.yaml", content="http:\n  max_retries: 2\n")["verdict"] == "PASS"

    # Declarative custom policy
    pol_rule = {**base, "rule_id": "pol-rule", "class": "custom-policy",
                "constraints": {"required_keys": ["metadata.namespace"], "forbidden_patterns": ["latest$"]}}
    assert reg.evaluate(pol_rule, path="p.yaml", content="metadata:\n  namespace: prod\nimage: app:latest")["verdict"] == "FAIL"
    assert reg.evaluate(pol_rule, path="p.yaml", content="metadata:\n  namespace: prod\nimage: app:1.2.3")["verdict"] == "PASS"

    # Draft rule ALWAYS downgraded to NEEDS_REVIEW
    draft_rule = {**thr_rule, "status": "draft", "review": {"status": "pending"}}
    assert reg.evaluate(draft_rule, path="cfg.yaml", content="http:\n  max_retries: 2\n")["verdict"] == "NEEDS_REVIEW"


def test_cli_toolkit_subcommands_never_print_secrets(tmp_path, capsys, monkeypatch):
    cli = _load_cli()
    state = tmp_path / "state"
    monkeypatch.setenv("API_ACCESS_TOKEN", "SUPER_SECRET_CLI_VALUE_12345")

    assert cli.main(["config-check", "--state-dir", str(state)]) == 0
    out = capsys.readouterr().out
    assert "SUPER_SECRET_CLI_VALUE_12345" not in out
    assert json.loads(out)["configured_flags"]["API_ACCESS_TOKEN"] is True

    assert cli.main(["health", "--state-dir", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "healthy"

    rec_file = tmp_path / "rec.json"
    rec_file.write_text(json.dumps(_sample_record("cli-1")), encoding="utf-8")
    assert cli.main(["ingest", "--file", str(rec_file), "--state-dir", str(state)]) == 0
    capsys.readouterr()

    assert cli.main([
        "retrieve", "--service", "checkout-api", "--environment", "prod",
        "--query", "HTTP 504 connection pool exhausted", "--state-dir", str(state),
    ]) == 0
    ret = json.loads(capsys.readouterr().out)
    assert ret["recommendations"][0]["incident_id"] == "cli-1"

    assert cli.main([
        "feedback", "--incident-id", "cli-1", "--actor", "cli-user",
        "--service", "checkout-api", "--environment", "prod",
        "--vote", "useful", "--outcome", "succeeded", "--state-dir", str(state),
    ]) == 0
    fb_id = json.loads(capsys.readouterr().out)["feedback_id"]

    exp_file = tmp_path / "export.json"
    assert cli.main(["export", "--state-dir", str(state), "--output", str(exp_file)]) == 0
    capsys.readouterr()
    assert exp_file.is_file()
    assert json.loads(exp_file.read_text(encoding="utf-8"))["records"][0]["incident_id"] == "cli-1"

    # Revert succeeds with explicit --local-admin
    assert cli.main(["feedback", "--revert", fb_id, "--local-admin", "--state-dir", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["reverted"] is True
