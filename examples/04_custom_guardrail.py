"""Example 4: Evaluating pluggable guardrail rules (resources, threshold, custom policy)."""

from dejavu_ops import DejaVuClient

client = DejaVuClient()

threshold_rule = {
    "schema_version": 1,
    "rule_id": "retry-cap-policy",
    "version": 1,
    "status": "active",
    "class": "config-threshold",
    "incident": {"id": "INC-RETRY-1"},
    "evidence": {"reference": "INC-RETRY-1/ev-1", "quote": "Unlimited retries amplified DB load 10x"},
    "constraints": {"key": "http.max_retries", "min": 0, "max": 3},
    "review": {"status": "reviewed", "reviewed_by": ["sre-lead"]},
}

unsafe_cfg = "http:\n  max_retries: 10\n"
safe_cfg = "http:\n  max_retries: 2\n"

print("Unsafe:", client.evaluate_guardrail(threshold_rule, path="config.yaml", content=unsafe_cfg)["verdict"])
print("Safe:  ", client.evaluate_guardrail(threshold_rule, path="config.yaml", content=safe_cfg)["verdict"])
