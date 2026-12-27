#!/usr/bin/env python3
"""Offline reproducible retrieval evaluation harness for DejaVu Ops.

Compares:
1. `baseline-keyword-unscoped`: naive keyword overlap without scope or error signatures
2. `adaptive-offline`: Phase 2 multi-signal strictly-scoped retriever
3. `adaptive-offline-with-feedback`: controlled Useful/Irrelevant rank-shift verification

Writes reproducible JSON and CSV reports to `evals/results/`.
Zero network calls, zero external inference, zero fabricated numbers.
"""

from __future__ import annotations

import csv
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models.incident_memory import IncidentMemoryRecord, RetrievalQuery  # noqa: E402
from app.services.adaptive_retrieval import AdaptiveRetriever, FeedbackLedger, baseline_retrieve  # noqa: E402

EVAL_NOW = datetime(2026, 12, 27, 0, 0, 0, tzinfo=timezone.utc)


def _load_split(path: Path) -> tuple[dict, List[IncidentMemoryRecord], List[dict]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    corpus = [IncidentMemoryRecord(**item) for item in raw["corpus"]]
    return raw, corpus, raw["queries"]


def _evaluate_mode(
    mode_name: str,
    corpus: List[IncidentMemoryRecord],
    queries: List[dict],
    retriever: AdaptiveRetriever | None,
) -> tuple[Dict[str, Any], List[Dict[str, Any]]]:
    p1_vals: List[float] = []
    p3_vals: List[float] = []
    r1_vals: List[float] = []
    r3_vals: List[float] = []
    rr_vals: List[float] = []
    latencies: List[float] = []
    cross_env_leaks = 0
    cross_svc_leaks = 0
    abstain_correct = 0
    abstain_total = 0
    per_query_rows: List[Dict[str, Any]] = []

    for q in queries:
        rq = RetrievalQuery(
            service=q["service"],
            environment=q["environment"],
            query_text=q["query_text"],
            error_signatures=q.get("error_signatures", []),
            technology_tags=q.get("technology_tags", []),
            top_k=3,
        )
        res = (
            baseline_retrieve(rq, corpus)
            if retriever is None
            else retriever.retrieve(rq, corpus, now=EVAL_NOW)
        )
        latencies.append(res.latency_ms)
        retrieved_ids = [r.incident_id for r in res.recommendations]
        expected = set(q.get("expected_relevant", []))
        expect_abstain = bool(q.get("expect_abstention", False))

        # Leakage counts
        for rec in res.recommendations:
            if rec.environment != rq.environment:
                cross_env_leaks += 1
            if rec.service != rq.service:
                cross_svc_leaks += 1

        if expect_abstain:
            abstain_total += 1
            if res.abstained:
                abstain_correct += 1
            p1 = p3 = r1 = r3 = rr = 1.0 if res.abstained else 0.0
        else:
            top1 = retrieved_ids[:1]
            top3 = retrieved_ids[:3]
            hits1 = len(set(top1) & expected)
            hits3 = len(set(top3) & expected)
            p1 = hits1 / 1.0
            p3 = hits3 / float(max(1, len(top3))) if top3 else 0.0
            r1 = hits1 / float(max(1, len(expected)))
            r3 = hits3 / float(max(1, len(expected)))
            rr = 0.0
            for idx, rid in enumerate(top3, 1):
                if rid in expected:
                    rr = 1.0 / idx
                    break

        p1_vals.append(p1)
        p3_vals.append(p3)
        r1_vals.append(r1)
        r3_vals.append(r3)
        rr_vals.append(rr)

        per_query_rows.append({
            "mode": mode_name,
            "query_id": q["query_id"],
            "category": q["category"],
            "service": q["service"],
            "environment": q["environment"],
            "expect_abstention": expect_abstain,
            "abstained": res.abstained,
            "expected_ids": "|".join(sorted(expected)),
            "retrieved_ids": "|".join(retrieved_ids),
            "precision_at_1": round(p1, 4),
            "precision_at_3": round(p3, 4),
            "recall_at_1": round(r1, 4),
            "recall_at_3": round(r3, 4),
            "reciprocal_rank": round(rr, 4),
            "latency_ms": res.latency_ms,
        })

    lat_sorted = sorted(latencies)
    p95_idx = min(len(lat_sorted) - 1, math.ceil(0.95 * len(lat_sorted)) - 1) if lat_sorted else 0
    summary = {
        "mode": mode_name,
        "query_count": len(queries),
        "precision_at_1": round(sum(p1_vals) / max(1, len(p1_vals)), 4),
        "precision_at_3": round(sum(p3_vals) / max(1, len(p3_vals)), 4),
        "recall_at_1": round(sum(r1_vals) / max(1, len(r1_vals)), 4),
        "recall_at_3": round(sum(r3_vals) / max(1, len(r3_vals)), 4),
        "mrr": round(sum(rr_vals) / max(1, len(rr_vals)), 4),
        "cross_env_leakage_count": cross_env_leaks,
        "cross_service_leakage_count": cross_svc_leaks,
        "abstention_correct": abstain_correct,
        "abstention_total": abstain_total,
        "abstention_accuracy": round(abstain_correct / abstain_total, 4) if abstain_total else None,
        "avg_latency_ms": round(sum(latencies) / max(1, len(latencies)), 3),
        "p95_latency_ms": round(lat_sorted[p95_idx], 3) if lat_sorted else 0.0,
    }
    return summary, per_query_rows


def _run_feedback_shift_check(corpus: List[IncidentMemoryRecord]) -> Dict[str, Any]:
    """Controlled test verifying bounded feedback shifts ranking and reverses cleanly."""
    query = RetrievalQuery(
        service="checkout-api",
        environment="prod",
        query_text="checkout-api HTTP 504 connection pool exhausted",
        error_signatures=["http_504", "connection_pool_exhausted"],
        technology_tags=["postgresql", "kubernetes"],
        top_k=3,
    )
    ledger = FeedbackLedger()
    retriever = AdaptiveRetriever(ledger)

    before = retriever.retrieve(query, corpus, now=EVAL_NOW)
    before_order = [r.incident_id for r in before.recommendations]

    # Demote rank-1 with irrelevant/failed feedback and boost rank-2 with useful/succeeded.
    if len(before_order) >= 2:
        first_id, second_id = before_order[0], before_order[1]
        fb1, _ = ledger.record(
            incident_id=first_id, actor_id="eval-sre-1",
            service="checkout-api", environment="prod",
            vote="irrelevant", action_outcome="failed",
        )
        fb2, _ = ledger.record(
            incident_id=second_id, actor_id="eval-sre-1",
            service="checkout-api", environment="prod",
            vote="useful", action_outcome="succeeded",
        )
        after = retriever.retrieve(query, corpus, now=EVAL_NOW)
        after_order = [r.incident_id for r in after.recommendations]

        ledger.revert(fb1.feedback_id)
        ledger.revert(fb2.feedback_id)
        reverted = retriever.retrieve(query, corpus, now=EVAL_NOW)
        reverted_order = [r.incident_id for r in reverted.recommendations]
        return {
            "before_order": before_order,
            "after_feedback_order": after_order,
            "after_revert_order": reverted_order,
            "ranking_shifted": after_order != before_order,
            "revert_restored_exact_order": reverted_order == before_order,
        }
    return {"ranking_shifted": False, "revert_restored_exact_order": False, "note": "fewer than 2 matches"}


def main() -> int:
    results_dir = ROOT / "evals" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    full_report: Dict[str, Any] = {
        "generated_at": EVAL_NOW.isoformat(),
        "offline_only": True,
        "external_inference_used": False,
        "splits": {},
    }
    all_csv_rows: List[Dict[str, Any]] = []

    for split_name, filename in [("development", "dataset_dev.json"), ("held_out", "dataset_heldout.json")]:
        raw, corpus, queries = _load_split(ROOT / "evals" / filename)
        base_summary, base_rows = _evaluate_mode("baseline-keyword-unscoped", corpus, queries, None)
        adap_summary, adap_rows = _evaluate_mode("adaptive-offline", corpus, queries, AdaptiveRetriever())
        full_report["splits"][split_name] = {
            "dataset_id": raw["dataset_id"],
            "corpus_size": len(corpus),
            "query_count": len(queries),
            "baseline": base_summary,
            "adaptive_offline": adap_summary,
        }
        for row in base_rows + adap_rows:
            row["split"] = split_name
            all_csv_rows.append(row)
        if split_name == "development":
            full_report["feedback_rank_shift_test"] = _run_feedback_shift_check(corpus)

    json_path = results_dir / "eval_results.json"
    json_path.write_text(json.dumps(full_report, indent=2) + "\n", encoding="utf-8")

    csv_path = results_dir / "eval_results.csv"
    fieldnames = list(all_csv_rows[0].keys())
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_csv_rows)

    print(f"Wrote {json_path} and {csv_path}")
    for sname, sdata in full_report["splits"].items():
        b, a = sdata["baseline"], sdata["adaptive_offline"]
        print(f"\n[{sname}] ({sdata['query_count']} queries, corpus={sdata['corpus_size']})")
        print(f"  baseline: P@1={b['precision_at_1']:.3f} P@3={b['precision_at_3']:.3f} R@3={b['recall_at_3']:.3f} MRR={b['mrr']:.3f} env_leaks={b['cross_env_leakage_count']} svc_leaks={b['cross_service_leakage_count']} abstain={b['abstention_accuracy']}")
        print(f"  adaptive: P@1={a['precision_at_1']:.3f} P@3={a['precision_at_3']:.3f} R@3={a['recall_at_3']:.3f} MRR={a['mrr']:.3f} env_leaks={a['cross_env_leakage_count']} svc_leaks={a['cross_service_leakage_count']} abstain={a['abstention_accuracy']} p95={a['p95_latency_ms']}ms")
    print("\n[feedback shift test]", json.dumps(full_report["feedback_rank_shift_test"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
