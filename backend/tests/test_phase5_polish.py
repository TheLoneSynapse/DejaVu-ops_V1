"""Phase 5 regression & concurrency tests:
- Unified _EXT_NAME_RE validation in GuardrailRegistry.register()
- Cross-process fcntl.flock + atomic persistence in LocalJsonMemoryStore.save()
- Update-not-clobbered guarantee across concurrent writers
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from dejavu_ops import (
    DejaVuClient,
    ExtensionError,
    GuardrailRegistry,
    IncidentMemoryRecord,
    LocalJsonMemoryStore,
)


def _make_record(iid: str, title: str = "Pool saturation") -> IncidentMemoryRecord:
    return IncidentMemoryRecord(
        incident_id=iid,
        title=title,
        service="checkout-api",
        environment="prod",
        symptoms=["HTTP 504"],
        error_signatures=["http_504"],
        technology_tags=["postgresql"],
    )


def _worker_write(args: tuple[str, str]) -> str:
    store_path, iid = args
    store = LocalJsonMemoryStore(Path(store_path))
    store.save(_make_record(iid, title=f"Incident {iid}"))
    return iid


def test_guardrail_registry_unifies_extension_name_validation():
    reg = GuardrailRegistry()

    class _DummyEvaluator:
        def __init__(self, rule_class: str):
            self.rule_class = rule_class

        def validate(self, rule: dict):
            return []

        def evaluate(self, rule: dict, *, path: str, content: str):
            return {"verdict": "NEEDS_REVIEW", "auto_deploy": False}

    for bad_name in ("../escape", "1starts-digit", "has space", "a", "", "a" * 66):
        with pytest.raises(ExtensionError, match="Invalid extension name"):
            reg.register(_DummyEvaluator(bad_name), reviewed=True)

    # Consistent with ExtensionRegistry: uppercase input is normalized to lowercase
    assert reg.register(_DummyEvaluator("BadCaps"), reviewed=True) == "badcaps"
    assert "badcaps" in reg.classes()

    # Valid normalized name succeeds
    registered = reg.register(_DummyEvaluator("custom-valid_rule-1"), reviewed=True)
    assert registered == "custom-valid_rule-1"
    assert "custom-valid_rule-1" in reg.classes()


def test_local_json_memory_store_thread_and_process_safety(tmp_path):
    store_path = tmp_path / "incident_memory.json"

    # Concurrent threads writing distinct incident IDs
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_worker_write, (str(store_path), f"t-{i:02d}")) for i in range(24)]
        for f in futs:
            f.result()

    # Concurrent processes writing distinct incident IDs (exercises fcntl.flock)
    with ProcessPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(_worker_write, [(str(store_path), f"p-{i:02d}") for i in range(20)]))
    assert len(ids) == 20

    # Verify JSON integrity and zero lost writes
    raw = json.loads(store_path.read_text(encoding="utf-8"))
    saved_ids = {r["incident_id"] for r in raw["records"]}
    expected_ids = {f"t-{i:02d}" for i in range(24)} | {f"p-{i:02d}" for i in range(20)}
    assert saved_ids == expected_ids

    # Stale handle must NOT clobber newer update written by another handle
    store_a = LocalJsonMemoryStore(store_path)
    store_b = LocalJsonMemoryStore(store_path)
    store_a.save(_make_record("shared-id", title="v1"))
    store_b.save(_make_record("shared-id", title="v2-authoritative"))
    store_a.save(_make_record("unrelated-id", title="extra"))

    fresh = LocalJsonMemoryStore(store_path)
    assert fresh.get("shared-id").title == "v2-authoritative"
    assert fresh.get("unrelated-id").title == "extra"


def test_sdk_client_still_compatible_with_locked_store(tmp_path):
    client = DejaVuClient(state_dir=tmp_path)
    rec = client.register_incident(_make_record("compat-1", title="Compat check"))
    assert rec.incident_id == "compat-1"
    reloaded = DejaVuClient(state_dir=tmp_path)
    assert reloaded.memory_store.get("compat-1").title == "Compat check"
