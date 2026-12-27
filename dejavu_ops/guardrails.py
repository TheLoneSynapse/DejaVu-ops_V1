"""Pluggable deterministic guardrail registry.

Reuses the existing `k8s-deployment-db-pool` evaluator unchanged and adds three
declarative, schema-validated, safe-by-default rule classes:
- `k8s-deployment-resources`: CPU/memory requests & limits (+ optional memory ceiling)
- `config-threshold`: numeric bounds inside YAML/JSON config files
- `custom-policy`: declarative required/forbidden key & regex checks (no code execution)
"""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

import yaml

from app.guardrails import (
    VERDICT_FAIL,
    VERDICT_PASS,
    VERDICT_REVIEW,
    evaluate as evaluate_db_pool,
    validate_rule as validate_db_pool_rule,
)
from app.guardrails.manifest import _StrictLoader
from app.guardrails.rules import is_valid_rule_id

from .extensions import ExtensionError, GuardrailEvaluator, _validate_ext_name


def _base_rule_problems(rule: dict) -> List[dict]:
    problems: List[dict] = []

    def req(cond: bool, code: str, msg: str) -> None:
        if not cond:
            problems.append({"code": code, "message": msg})

    req(isinstance(rule, dict), "not-an-object", "rule must be a JSON object")
    if not isinstance(rule, dict):
        return problems
    req(rule.get("schema_version") == 1, "schema", "schema_version must be 1")
    req(is_valid_rule_id(rule.get("rule_id")), "rule-id", "rule_id must match ^[a-z0-9][a-z0-9-]{0,63}$")
    ver = rule.get("version")
    req(isinstance(ver, int) and not isinstance(ver, bool) and ver >= 1, "version", "version must be integer >= 1")
    req(bool((rule.get("evidence") or {}).get("quote")), "evidence-quote", "evidence.quote is required")
    req(bool((rule.get("evidence") or {}).get("reference")), "evidence-reference", "evidence.reference is required")
    req(bool((rule.get("incident") or {}).get("id")), "incident-id", "incident.id is required")
    req(rule.get("status") in ("draft", "active"), "status", "status must be 'draft' or 'active'")
    req((rule.get("review") or {}).get("status") in ("pending", "reviewed"), "review-status", "review.status must be 'pending' or 'reviewed'")
    return problems


def _review_gate(rule: dict, problems: List[dict], *, path: str) -> Optional[dict]:
    gate = list(problems)
    if not gate:
        if rule.get("status") != "active":
            gate.append({"code": "rule-draft", "message": "draft rules cannot issue PASS/FAIL; human review required"})
        elif (rule.get("review") or {}).get("status") != "reviewed":
            gate.append({"code": "rule-unreviewed", "message": "unreviewed rules cannot issue PASS/FAIL"})
    if gate:
        return {
            "verdict": VERDICT_REVIEW,
            "rule_id": rule.get("rule_id"),
            "rule_class": rule.get("class"),
            "path": path,
            "message": "REVIEW REQUIRED — " + "; ".join(p["message"] for p in gate),
            "checks": gate,
            "auto_deploy": False,
        }
    return None


def _parse_memory_mib(raw: object) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(Ki|Mi|Gi|Ti|K|M|G|T)?", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or ""
    factors = {"Ki": 1 / 1024, "Mi": 1.0, "Gi": 1024.0, "Ti": 1024 * 1024, "K": 1 / 1000, "M": 1.0, "G": 1000.0, "T": 1_000_000.0, "": 1 / (1024 * 1024)}
    return val * factors[unit]


class DbPoolEvaluator:
    """Adapter delegating unchanged to `app.guardrails.evaluator.evaluate`."""

    rule_class = "k8s-deployment-db-pool"

    def validate(self, rule: dict) -> List[dict]:
        return validate_db_pool_rule(rule)

    def evaluate(self, rule: dict, *, path: str, content: str) -> dict:
        return evaluate_db_pool(rule, path=path, content=content)


class ResourceLimitsEvaluator:
    """Enforces container CPU/memory requests & limits and optional max memory MiB."""

    rule_class = "k8s-deployment-resources"

    def validate(self, rule: dict) -> List[dict]:
        problems = _base_rule_problems(rule)
        target = rule.get("target") or {}
        if not target.get("deployment") or not target.get("container") or not target.get("namespace"):
            problems.append({"code": "target", "message": "target.{namespace,deployment,container} required"})
        max_mem = (rule.get("constraints") or {}).get("max_memory_mib")
        if max_mem is not None and (isinstance(max_mem, bool) or not isinstance(max_mem, (int, float)) or max_mem <= 0):
            problems.append({"code": "max-memory-mib", "message": "constraints.max_memory_mib must be positive number"})
        return problems

    def evaluate(self, rule: dict, *, path: str, content: str) -> dict:
        gated = _review_gate(rule, self.validate(rule), path=path)
        if gated:
            return gated
        if "{{" in content or "{%" in content:
            return _review_gate(rule, [{"code": "helm-template", "message": "render Helm chart before checking"}], path=path)
        try:
            docs = [d for d in yaml.load_all(content, Loader=_StrictLoader) if isinstance(d, dict)]
        except yaml.YAMLError as exc:
            return _review_gate(rule, [{"code": "unreadable-yaml", "message": str(exc)}], path=path)

        target = rule["target"]
        dep = next((d for d in docs if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == target["deployment"]), None)
        if not dep:
            return _review_gate(rule, [{"code": "missing-deployment", "message": f"Deployment {target['deployment']!r} not found"}], path=path)
        ns = (dep.get("metadata") or {}).get("namespace")
        if ns != target["namespace"]:
            return _review_gate(rule, [{"code": "namespace-mismatch", "message": f"expected namespace {target['namespace']!r}, got {ns!r}"}], path=path)

        containers = (((dep.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or []
        cont = next((c for c in containers if isinstance(c, dict) and c.get("name") == target["container"]), None)
        if not cont:
            return _review_gate(rule, [{"code": "missing-container", "message": f"container {target['container']!r} not found"}], path=path)

        res = cont.get("resources") or {}
        reqs = res.get("requests") or {}
        lims = res.get("limits") or {}
        failures = []
        for section_name, section in (("requests", reqs), ("limits", lims)):
            for key in ("cpu", "memory"):
                if not section.get(key):
                    failures.append(f"missing resources.{section_name}.{key}")
        max_mem = (rule.get("constraints") or {}).get("max_memory_mib")
        mem_mib = _parse_memory_mib(lims.get("memory"))
        if max_mem is not None and mem_mib is not None and mem_mib > max_mem:
            failures.append(f"memory limit {mem_mib:.1f}Mi > max_memory_mib {max_mem}Mi")

        verdict = VERDICT_FAIL if failures else VERDICT_PASS
        return {
            "verdict": verdict,
            "rule_id": rule["rule_id"],
            "rule_class": self.rule_class,
            "path": path,
            "message": f"{verdict} — " + ("; ".join(failures) if failures else "resource requests/limits satisfy rule"),
            "checks": [{"code": "resource-constraint", "message": f} for f in failures],
            "auto_deploy": False,
        }


def _dotted_lookup(data: dict, dotted_key: str):
    cur = data
    for part in dotted_key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


class ConfigThresholdEvaluator:
    """Checks numeric min/max bounds inside YAML or JSON configuration files."""

    rule_class = "config-threshold"

    def validate(self, rule: dict) -> List[dict]:
        problems = _base_rule_problems(rule)
        c = rule.get("constraints") or {}
        if not c.get("key") or not isinstance(c.get("key"), str):
            problems.append({"code": "key", "message": "constraints.key is required"})
        if c.get("min") is None and c.get("max") is None:
            problems.append({"code": "bounds", "message": "constraints.min or constraints.max is required"})
        return problems

    def evaluate(self, rule: dict, *, path: str, content: str) -> dict:
        gated = _review_gate(rule, self.validate(rule), path=path)
        if gated:
            return gated
        try:
            data = json.loads(content) if path.lower().endswith(".json") else yaml.load(content, Loader=_StrictLoader)
        except Exception as exc:
            return _review_gate(rule, [{"code": "unreadable-config", "message": str(exc)}], path=path)
        if not isinstance(data, dict):
            return _review_gate(rule, [{"code": "not-an-object", "message": "config root must be a mapping"}], path=path)

        c = rule["constraints"]
        found, val = _dotted_lookup(data, c["key"])
        if not found:
            return _review_gate(rule, [{"code": "missing-key", "message": f"key {c['key']!r} not found"}], path=path)
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return _review_gate(rule, [{"code": "non-numeric", "message": f"key {c['key']!r} is not numeric"}], path=path)

        failures = []
        if c.get("min") is not None and val < c["min"]:
            failures.append(f"{c['key']}={val} < min {c['min']}")
        if c.get("max") is not None and val > c["max"]:
            failures.append(f"{c['key']}={val} > max {c['max']}")
        verdict = VERDICT_FAIL if failures else VERDICT_PASS
        return {
            "verdict": verdict,
            "rule_id": rule["rule_id"],
            "rule_class": self.rule_class,
            "path": path,
            "message": f"{verdict} — " + ("; ".join(failures) if failures else f"{c['key']}={val} within bounds"),
            "checks": [{"code": "threshold", "message": f} for f in failures],
            "auto_deploy": False,
        }


class DeclarativePolicyEvaluator:
    """Checks declarative required keys & forbidden regex patterns (no arbitrary code)."""

    rule_class = "custom-policy"

    def validate(self, rule: dict) -> List[dict]:
        problems = _base_rule_problems(rule)
        c = rule.get("constraints") or {}
        if not c.get("required_keys") and not c.get("forbidden_patterns"):
            problems.append({"code": "policy", "message": "constraints.required_keys or forbidden_patterns required"})
        for pat in c.get("forbidden_patterns") or []:
            try:
                re.compile(pat)
            except re.error as exc:
                problems.append({"code": "invalid-regex", "message": f"invalid regex {pat!r}: {exc}"})
        return problems

    def evaluate(self, rule: dict, *, path: str, content: str) -> dict:
        gated = _review_gate(rule, self.validate(rule), path=path)
        if gated:
            return gated
        c = rule["constraints"]
        failures = []
        if c.get("required_keys"):
            try:
                data = yaml.load(content, Loader=_StrictLoader)
            except Exception as exc:
                return _review_gate(rule, [{"code": "unreadable-yaml", "message": str(exc)}], path=path)
            if not isinstance(data, dict):
                return _review_gate(rule, [{"code": "not-an-object", "message": "document must be a mapping"}], path=path)
            for key in c["required_keys"]:
                ok, _ = _dotted_lookup(data, key)
                if not ok:
                    failures.append(f"missing required key {key!r}")
        for pat in c.get("forbidden_patterns") or []:
            if re.search(pat, content):
                failures.append(f"matched forbidden pattern {pat!r}")
        verdict = VERDICT_FAIL if failures else VERDICT_PASS
        return {
            "verdict": verdict,
            "rule_id": rule["rule_id"],
            "rule_class": self.rule_class,
            "path": path,
            "message": f"{verdict} — " + ("; ".join(failures) if failures else "policy checks passed"),
            "checks": [{"code": "policy", "message": f} for f in failures],
            "auto_deploy": False,
        }


class GuardrailRegistry:
    """Explicit registry of deterministic guardrail evaluators."""

    def __init__(self) -> None:
        self._evaluators: Dict[str, GuardrailEvaluator] = {}
        for ev in (
            DbPoolEvaluator(),
            ResourceLimitsEvaluator(),
            ConfigThresholdEvaluator(),
            DeclarativePolicyEvaluator(),
        ):
            self._evaluators[ev.rule_class] = ev

    def register(self, evaluator: GuardrailEvaluator, *, reviewed: bool = False) -> str:
        if not reviewed:
            raise ExtensionError("Custom guardrail evaluator requires reviewed=True.")
        if not isinstance(evaluator, GuardrailEvaluator):
            raise ExtensionError("Evaluator must implement GuardrailEvaluator protocol.")
        key = _validate_ext_name(getattr(evaluator, "rule_class", ""))
        self._evaluators[key] = evaluator
        return key

    def classes(self) -> List[str]:
        return sorted(self._evaluators)

    def get(self, rule_class: str) -> GuardrailEvaluator:
        ev = self._evaluators.get(rule_class)
        if ev is None:
            raise ExtensionError(f"Unsupported rule class {rule_class!r}. Registered: {self.classes()}")
        return ev

    def evaluate(self, rule: dict, *, path: str, content: str) -> dict:
        ev = self.get(rule.get("class", ""))
        result = ev.evaluate(rule, path=path, content=content)
        # Enforce invariant: draft/unreviewed rules never emit PASS/FAIL even from custom evaluators.
        if (rule.get("status") != "active" or (rule.get("review") or {}).get("status") != "reviewed") and result.get("verdict") in (VERDICT_PASS, VERDICT_FAIL):
            return {
                "verdict": VERDICT_REVIEW,
                "rule_id": rule.get("rule_id"),
                "rule_class": rule.get("class"),
                "path": path,
                "message": "REVIEW REQUIRED — draft/unreviewed rules cannot enforce PASS/FAIL",
                "checks": [{"code": "rule-unreviewed", "message": "human review required"}],
                "auto_deploy": False,
            }
        return result
