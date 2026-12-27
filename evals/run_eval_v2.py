#!/usr/bin/env python3
"""Generate versioned held-out v2 synthetic dataset (52 diverse queries) and
run A/B/C/D ablation evaluation without touching historical v1 artifacts.

Modes compared:
  A. unscoped-keyword           (no scope gate, no signatures, no recency/eff/feedback)
  B. scoped-keyword             (hard service+env gate, keyword overlap only)
  C. scoped-adaptive-no-fb      (hard gate + IDF keyword + signatures + eff + recency + abstention)
  D. scoped-adaptive-with-fb    (C + bounded duplicate-safe FeedbackLedger including adversarial votes)

Note: Synthetic evaluation verifies isolation, ranking ablations, abstention, and
feedback resilience. It does NOT establish real-world production accuracy.
"""

from __future__ import annotations

import csv
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models.incident_memory import IncidentMemoryRecord, RetrievalQuery  # noqa: E402
from app.services.adaptive_retrieval import (  # noqa: E402
    AdaptiveRetriever,
    FeedbackLedger,
    RetrievalResult,
    baseline_retrieve,
    tokenize,
)

EVAL_NOW = datetime(2026, 12, 27, 0, 0, 0, tzinfo=timezone.utc)
DATASET_PATH = ROOT / "evals" / "dataset_heldout_v2.json"
RESULTS_DIR = ROOT / "evals" / "results"


def _rec(
    iid: str,
    title: str,
    svc: str,
    env: str,
    symptoms: List[str],
    sigs: List[str],
    tech: List[str],
    root_cause: str | None,
    remediations: List[dict],
    occurred: str,
    resolved: str | None = None,
    evidence: List[dict] | None = None,
    status: str = "synthetic",
) -> dict:
    return {
        "incident_id": iid,
        "title": title,
        "service": svc,
        "environment": env,
        "symptoms": symptoms,
        "error_signatures": sigs,
        "technology_tags": tech,
        "verified_root_cause": root_cause,
        "remediation_actions": remediations,
        "recovery_outcome": "Recovered" if resolved else None,
        "evidence_references": evidence if evidence is not None else [{"ref_id": f"ev-{iid}", "kind": "log", "summary": title, "verified": True}],
        "occurred_at": occurred,
        "resolved_at": resolved,
        "provenance": {"source_system": "eval-v2-synthetic", "is_synthetic": True},
        "verification_status": status,
    }


def _build_dataset_v2() -> dict:
    ok_rem = lambda a: [{"action": a, "status": "succeeded", "outcome_summary": "Recovered", "verified": True}]
    bad_rem = lambda a: [{"action": a, "status": "failed", "outcome_summary": "No improvement / worsened", "verified": True}]

    corpus = [
        # checkout-api / prod
        _rec("v2-chk-pool-new", "Checkout rollout DB pool exhaustion (recent)", "checkout-api", "prod",
             ["HTTP 504", "connection pool exhausted", "rollout surge"], ["http_504", "connection_pool_exhausted", "max_surge", "db_pool_size"],
             ["postgresql", "kubernetes"], "17 surge pods x pool 15 > 160 reserved", ok_rem("Lower DB_POOL_SIZE to 9"), "2026-12-10T10:00:00Z", "2026-12-10T10:30:00Z"),
        _rec("v2-chk-pool-old", "Checkout rollout DB pool exhaustion (outdated 2025)", "checkout-api", "prod",
             ["HTTP 504", "connection pool exhausted", "rollout surge"], ["http_504", "connection_pool_exhausted", "max_surge", "db_pool_size"],
             ["postgresql", "kubernetes"], "Legacy pool cap before PgBouncer migration", ok_rem("Scale pool to 12"), "2025-02-01T10:00:00Z", "2025-02-01T10:40:00Z"),
        _rec("v2-chk-pool-dup", "Checkout rollout DB pool exhaustion (duplicate ticket)", "checkout-api", "prod",
             ["HTTP 504", "connection pool exhausted", "rollout surge"], ["http_504", "connection_pool_exhausted", "max_surge", "db_pool_size"],
             ["postgresql", "kubernetes"], "Duplicate entry of 2026-12-10 saturation", ok_rem("Lower DB_POOL_SIZE to 9"), "2026-12-10T10:05:00Z", "2026-12-10T10:35:00Z"),
        _rec("v2-chk-pool-conflict", "Checkout blind restart failed during pool exhaustion", "checkout-api", "prod",
             ["HTTP 504", "connection pool exhausted", "DB pressure"], ["http_504", "connection_pool_exhausted"],
             ["postgresql", "kubernetes"], None, bad_rem("kubectl rollout restart without pool fix"), "2026-12-11T09:00:00Z", None, evidence=[], status="hypothesis"),
        _rec("v2-chk-seqscan", "Checkout HTTP 504 from missing composite index", "checkout-api", "prod",
             ["HTTP 504", "slow sequential scan on orders"], ["http_504"],
             ["postgresql"], "Missing index on orders(customer_id, created_at)", ok_rem("Create index concurrently"), "2026-11-15T08:00:00Z", "2026-11-15T08:40:00Z"),
        _rec("v2-chk-oom", "Checkout OOMKilled Exit Code 137", "checkout-api", "prod",
             ["OOMKilled", "Exit Code 137", "memory limit"], ["oom_killed", "exit_code_137", "memory_limit"],
             ["kubernetes", "redis"], "Unbounded cache hit 512Mi limit", ok_rem("Bound LRU cache and raise memory limit"), "2026-11-20T12:00:00Z", "2026-11-20T12:30:00Z"),
        _rec("v2-chk-tls", "Checkout TLS certificate expired", "checkout-api", "prod",
             ["TLS handshake failure", "certificate expired"], ["tls_handshake", "certificate_expired"],
             ["nginx", "kubernetes"], "cert-manager DNS01 blocked", ok_rem("Renew cert manually"), "2026-10-02T05:00:00Z", "2026-10-02T05:20:00Z"),
        _rec("v2-chk-retry", "Checkout webhook retry storm pool timeout", "checkout-api", "prod",
             ["retry storm", "pool timeout", "too many connections"], ["retry_storm", "pool_timeout", "too_many_connections"],
             ["postgresql", "http"], "Immediate retry loop amplified traffic 10x", ok_rem("Add exponential backoff with jitter"), "2026-11-25T16:00:00Z", "2026-11-25T16:40:00Z"),
        # checkout-api / staging
        _rec("v2-chk-stg-pool", "Checkout staging pool exhaustion", "checkout-api", "staging",
             ["connection pool exhausted", "DB_POOL_SIZE exceeded"], ["connection_pool_exhausted", "db_pool_size"],
             ["postgresql", "kubernetes"], "Staging load test saturated 40 conns", ok_rem("Cap staging pool at 4"), "2026-12-01T10:00:00Z", "2026-12-01T10:20:00Z"),
        _rec("v2-chk-stg-dns", "Checkout staging CoreDNS timeout", "checkout-api", "staging",
             ["DNS timeout", "HTTP 503"], ["dns_timeout", "http_503"],
             ["kubernetes", "coredns"], "CoreDNS replica scaled to zero in staging", ok_rem("Restore CoreDNS replicas"), "2026-11-12T10:00:00Z", "2026-11-12T10:15:00Z"),
        # orders-api / prod
        _rec("v2-ord-deadlock", "Orders PostgreSQL deadlock SQLSTATE 40P01", "orders-api", "prod",
             ["deadlock", "SQLSTATE 40P01", "lock waits"], ["deadlock", "sqlstate_40p01"],
             ["postgresql", "go"], "Inconsistent row lock ordering", ok_rem("Sort product IDs before FOR UPDATE"), "2026-11-01T10:00:00Z", "2026-11-01T10:50:00Z"),
        _rec("v2-ord-deadlock-bad", "Orders blind pod restart during deadlock", "orders-api", "prod",
             ["deadlock", "SQLSTATE 40P01"], ["deadlock", "sqlstate_40p01"],
             ["postgresql", "go"], None, bad_rem("Restart orders-api pods"), "2026-11-02T10:00:00Z", None, evidence=[], status="hypothesis"),
        _rec("v2-ord-schema", "Orders schema mismatch after deploy", "orders-api", "prod",
             ["schema mismatch", "HTTP 500 column missing"], ["schema_mismatch", "http_500"],
             ["postgresql", "go"], "Binary deployed ahead of migration", ok_rem("Rollback binary, run additive migration"), "2026-12-05T10:00:00Z", "2026-12-05T10:20:00Z"),
        _rec("v2-ord-ambig-500", "Orders generic HTTP 500 spike (ambiguous)", "orders-api", "prod",
             ["HTTP 500 errors", "elevated latency"], ["http_500"],
             ["go"], None, [{"action": "Check logs", "status": "unverified", "outcome_summary": "Transient", "verified": False}], "2026-10-10T10:00:00Z", None, evidence=[], status="unverified"),
        # orders-api / staging
        _rec("v2-ord-stg-deadlock", "Orders staging deadlock during load test", "orders-api", "staging",
             ["deadlock", "SQLSTATE 40P01"], ["deadlock", "sqlstate_40p01"],
             ["postgresql", "go"], "Staging synthetic contention", ok_rem("Sort lock order"), "2026-12-03T10:00:00Z", "2026-12-03T10:15:00Z"),
        # payments-api / prod
        _rec("v2-pay-429", "Payments upstream HTTP 429 rate limiting", "payments-api", "prod",
             ["429", "rate limited", "circuit breaker", "HTTP 503"], ["429", "rate_limited", "circuit_breaker", "http_503"],
             ["python", "http"], "Burst exceeded vendor quota", ok_rem("Enable client token bucket limiter"), "2026-11-18T12:00:00Z", "2026-11-18T12:30:00Z"),
        _rec("v2-pay-imgpull", "Payments ImagePullBackOff expired secret", "payments-api", "prod",
             ["ImagePullBackOff", "registry 401"], ["imagepullbackoff"],
             ["kubernetes", "docker"], "Expired imagePullSecret", ok_rem("Rotate pull secret"), "2026-10-20T18:00:00Z", "2026-10-20T18:15:00Z"),
        _rec("v2-pay-pool", "Payments DB connection pool exhausted", "payments-api", "prod",
             ["connection pool exhausted", "too many connections"], ["connection_pool_exhausted", "too_many_connections"],
             ["postgresql", "python"], "Unclosed DB session in webhook handler", ok_rem("Close session in finally block"), "2026-12-08T14:00:00Z", "2026-12-08T14:25:00Z"),
        # auth-service / prod
        _rec("v2-auth-dns", "Auth CoreDNS timeout breaking JWKS fetch", "auth-service", "prod",
             ["DNS timeout", "HTTP 503", "jwks"], ["dns_timeout", "http_503"],
             ["kubernetes", "coredns"], "conntrack table saturated by ndots:5", ok_rem("Set ndots:2 and enable NodeLocal DNSCache"), "2026-11-05T07:00:00Z", "2026-11-05T07:45:00Z"),
        _rec("v2-auth-tls", "Auth TLS handshake failure expired cert", "auth-service", "prod",
             ["TLS handshake failure", "certificate expired"], ["tls_handshake", "certificate_expired"],
             ["kubernetes", "nginx"], "Expired intermediate CA bundle", ok_rem("Update CA bundle"), "2026-09-12T06:00:00Z", "2026-09-12T06:25:00Z"),
        # media-worker / prod
        _rec("v2-med-disk", "Media worker CrashLoopBackOff disk full", "media-worker", "prod",
             ["CrashLoopBackOff", "disk full", "ENOSPC"], ["crashloopbackoff", "disk_full"],
             ["kubernetes", "linux"], "Debug logs filled ephemeral volume", ok_rem("Disable debug logs and rotate"), "2026-11-22T15:00:00Z", "2026-11-22T15:25:00Z"),
        _rec("v2-med-oom", "Media worker OOMKilled transcode spike", "media-worker", "prod",
             ["OOMKilled", "Exit Code 137"], ["oom_killed", "exit_code_137"],
             ["kubernetes", "ffmpeg"], "4K job exceeded 2Gi limit", ok_rem("Raise worker memory limit to 4Gi"), "2026-11-29T16:00:00Z", "2026-11-29T16:20:00Z"),
    ]

    # 52 diverse queries across every required category.
    queries: List[dict] = []

    def add(qid: str, cat: str, svc: str, env: str, text: str, sigs: List[str], tech: List[str], expected: List[str], abstain: bool = False):
        queries.append({
            "query_id": qid,
            "category": cat,
            "service": svc,
            "environment": env,
            "query_text": text,
            "error_signatures": sigs,
            "technology_tags": tech,
            "expected_relevant": expected,
            "expect_abstention": abstain,
        })

    # 1. Repeated / duplicate / outdated / conflicting (checkout-api/prod)
    add("q01", "repeated_incident", "checkout-api", "prod", "checkout rollout maxSurge DB_POOL_SIZE=15 HTTP 504 connection pool exhausted", ["http_504", "connection_pool_exhausted", "max_surge", "db_pool_size"], ["postgresql", "kubernetes"], ["v2-chk-pool-new", "v2-chk-pool-dup"])
    add("q02", "outdated_vs_recent", "checkout-api", "prod", "rollout surge DB_POOL_SIZE connection pool exhausted HTTP 504", ["http_504", "connection_pool_exhausted", "db_pool_size"], ["postgresql", "kubernetes"], ["v2-chk-pool-new", "v2-chk-pool-dup"])
    add("q03", "conflicting_remediation", "checkout-api", "prod", "HTTP 504 connection pool exhausted during rollout restart attempt", ["http_504", "connection_pool_exhausted"], ["postgresql", "kubernetes"], ["v2-chk-pool-new", "v2-chk-pool-dup"])
    add("q04", "duplicate_incident", "checkout-api", "prod", "Surge deploy exceeded reserved postgres connections HTTP 504 max_surge DB_POOL_SIZE", ["http_504", "max_surge", "db_pool_size"], ["postgresql", "kubernetes"], ["v2-chk-pool-new", "v2-chk-pool-dup"])
    add("q05", "similar_symptom_diff_cause", "checkout-api", "prod", "HTTP 504 slow sequential scan on orders missing composite index", ["http_504"], ["postgresql"], ["v2-chk-seqscan"])
    add("q06", "similar_symptom_diff_cause", "checkout-api", "prod", "orders table sequential scan latency causing HTTP 504", ["http_504"], ["postgresql"], ["v2-chk-seqscan"])
    add("q07", "oom_memory", "checkout-api", "prod", "Pod OOMKilled Exit Code 137 memory limit exceeded on redis cache", ["oom_killed", "exit_code_137", "memory_limit"], ["kubernetes", "redis"], ["v2-chk-oom"])
    add("q08", "oom_memory", "checkout-api", "prod", "Unbounded cache hit memory limit causing Exit Code 137", ["exit_code_137", "memory_limit"], ["redis"], ["v2-chk-oom"])
    add("q09", "tls_cert", "checkout-api", "prod", "TLS handshake failure certificate expired on nginx ingress", ["tls_handshake", "certificate_expired"], ["nginx", "kubernetes"], ["v2-chk-tls"])
    add("q10", "tls_cert", "checkout-api", "prod", "cert-manager renewal blocked certificate expired TLS handshake", ["tls_handshake", "certificate_expired"], ["nginx"], ["v2-chk-tls"])
    add("q11", "retry_storm", "checkout-api", "prod", "webhook retry storm causing pool timeout and too many connections", ["retry_storm", "pool_timeout", "too_many_connections"], ["postgresql", "http"], ["v2-chk-retry"])
    add("q12", "retry_storm", "checkout-api", "prod", "immediate retries amplified traffic retry storm too many connections", ["retry_storm", "too_many_connections"], ["postgresql"], ["v2-chk-retry"])

    # 2. Cross-environment isolation
    add("q13", "cross_environment", "checkout-api", "staging", "connection pool exhausted DB_POOL_SIZE exceeded staging test", ["connection_pool_exhausted", "db_pool_size"], ["postgresql"], ["v2-chk-stg-pool"])
    add("q14", "cross_environment", "checkout-api", "staging", "staging load test DB_POOL_SIZE saturation", ["db_pool_size"], ["postgresql"], ["v2-chk-stg-pool"])
    add("q15", "cross_environment", "checkout-api", "staging", "CoreDNS DNS timeout HTTP 503 in staging", ["dns_timeout", "http_503"], ["kubernetes", "coredns"], ["v2-chk-stg-dns"])
    add("q16", "cross_environment", "orders-api", "staging", "staging deadlock SQLSTATE 40P01 load test", ["deadlock", "sqlstate_40p01"], ["postgresql", "go"], ["v2-ord-stg-deadlock"])
    add("q17", "cross_environment", "orders-api", "staging", "row lock ordering deadlock in staging", ["deadlock"], ["postgresql"], ["v2-ord-stg-deadlock"])
    add("q18", "cross_environment_empty", "payments-api", "staging", "connection pool exhausted HTTP 504", ["connection_pool_exhausted", "http_504"], ["postgresql"], [], abstain=True)
    add("q19", "cross_environment_empty", "auth-service", "staging", "DNS timeout HTTP 503 jwks", ["dns_timeout", "http_503"], ["kubernetes"], [], abstain=True)
    add("q20", "cross_environment_empty", "media-worker", "staging", "CrashLoopBackOff disk full ENOSPC", ["crashloopbackoff", "disk_full"], ["kubernetes"], [], abstain=True)

    # 3. Cross-service isolation (same symptoms, different service!)
    add("q21", "cross_service", "orders-api", "prod", "PostgreSQL deadlock SQLSTATE 40P01 on inventory lock waits", ["deadlock", "sqlstate_40p01"], ["postgresql", "go"], ["v2-ord-deadlock"])
    add("q22", "cross_service", "orders-api", "prod", "flash sale batch updates deadlock SQLSTATE 40P01", ["deadlock", "sqlstate_40p01"], ["postgresql"], ["v2-ord-deadlock"])
    add("q23", "cross_service", "orders-api", "prod", "schema mismatch HTTP 500 column missing after deploy", ["schema_mismatch", "http_500"], ["postgresql", "go"], ["v2-ord-schema"])
    add("q24", "cross_service", "orders-api", "prod", "binary deployed ahead of database migration schema mismatch", ["schema_mismatch"], ["postgresql"], ["v2-ord-schema"])
    add("q25", "cross_service", "payments-api", "prod", "upstream 429 rate limited tripped circuit breaker HTTP 503", ["429", "rate_limited", "circuit_breaker", "http_503"], ["python", "http"], ["v2-pay-429"])
    add("q26", "cross_service", "payments-api", "prod", "vendor 429 quota exceeded circuit breaker opened", ["429", "circuit_breaker"], ["python"], ["v2-pay-429"])
    add("q27", "cross_service", "payments-api", "prod", "ImagePullBackOff expired registry secret 401", ["imagepullbackoff"], ["kubernetes", "docker"], ["v2-pay-imgpull"])
    add("q28", "cross_service", "payments-api", "prod", "connection pool exhausted too many connections unclosed webhook session", ["connection_pool_exhausted", "too_many_connections"], ["postgresql", "python"], ["v2-pay-pool"])
    add("q29", "cross_service", "auth-service", "prod", "DNS timeout HTTP 503 CoreDNS conntrack ndots:5 jwks", ["dns_timeout", "http_503"], ["kubernetes", "coredns"], ["v2-auth-dns"])
    add("q30", "cross_service", "auth-service", "prod", "TLS handshake failure certificate expired intermediate CA", ["tls_handshake", "certificate_expired"], ["nginx", "kubernetes"], ["v2-auth-tls"])
    add("q31", "cross_service", "media-worker", "prod", "CrashLoopBackOff disk full ENOSPC debug logs", ["crashloopbackoff", "disk_full"], ["kubernetes", "linux"], ["v2-med-disk"])
    add("q32", "cross_service", "media-worker", "prod", "transcode worker OOMKilled Exit Code 137", ["oom_killed", "exit_code_137"], ["kubernetes", "ffmpeg"], ["v2-med-oom"])

    # 4. Ambiguous symptoms & conflicting outcomes
    add("q33", "ambiguous_symptom", "orders-api", "prod", "HTTP 500 elevated latency during traffic spike", ["http_500"], ["go"], ["v2-ord-ambig-500", "v2-ord-schema"])
    add("q34", "ambiguous_symptom", "checkout-api", "prod", "HTTP 504 errors increasing slowly", ["http_504"], ["postgresql"], ["v2-chk-seqscan", "v2-chk-pool-new"])
    add("q35", "conflicting_remediation", "orders-api", "prod", "deadlock SQLSTATE 40P01 considering pod restart", ["deadlock", "sqlstate_40p01"], ["postgresql", "go"], ["v2-ord-deadlock"])
    add("q36", "ambiguous_symptom", "payments-api", "prod", "HTTP 503 intermittent failures on vendor calls", ["http_503"], ["python"], ["v2-pay-429"])

    # 5. Unseen failure types / no relevant historical memory (MUST abstain!)
    add("q37", "unseen_failure", "checkout-api", "prod", "GraphQL federation subgraph schema deprecation telemetry warning", [], ["graphql"], [], abstain=True)
    add("q38", "unseen_failure", "checkout-api", "prod", "CSS button alignment regression on Safari mobile viewport", [], ["css", "safari"], [], abstain=True)
    add("q39", "unseen_failure", "orders-api", "prod", "Kafka consumer rebalance lag on analytics topic", [], ["kafka"], [], abstain=True)
    add("q40", "unseen_failure", "orders-api", "prod", "PDF invoice font kerning broken for Cyrillic glyphs", [], ["pdf"], [], abstain=True)
    add("q41", "unseen_failure", "payments-api", "prod", "gRPC reflection disabled on internal debugging port", [], ["grpc"], [], abstain=True)
    add("q42", "unseen_failure", "auth-service", "prod", "SAML clock skew warning from legacy identity partner", [], ["saml"], [], abstain=True)
    add("q43", "unseen_failure", "media-worker", "prod", "Audio codec AAC bitrate mismatch on podcast upload", [], ["aac"], [], abstain=True)
    add("q44", "no_history_service", "search-api", "prod", "connection pool exhausted HTTP 504 deadlock", ["connection_pool_exhausted", "http_504", "deadlock"], ["elasticsearch"], [], abstain=True)
    add("q45", "no_history_service", "notifications-api", "prod", "OOMKilled Exit Code 137 retry storm", ["oom_killed", "exit_code_137", "retry_storm"], ["nodejs"], [], abstain=True)
    add("q46", "no_history_service", "analytics-api", "prod", "TLS handshake certificate expired DNS timeout", ["tls_handshake", "certificate_expired", "dns_timeout"], ["clickhouse"], [], abstain=True)

    # 6. Adversarial / misleading technology or wording distractors
    add("q47", "adversarial_tech_mismatch", "checkout-api", "prod", "connection pool exhausted HTTP 504 max_surge", ["connection_pool_exhausted", "http_504"], ["mongodb"], [], abstain=True)
    add("q48", "adversarial_feedback_target", "checkout-api", "prod", "HTTP 504 connection pool exhausted rollout DB_POOL_SIZE", ["http_504", "connection_pool_exhausted", "db_pool_size"], ["postgresql", "kubernetes"], ["v2-chk-pool-new", "v2-chk-pool-dup"])
    add("q49", "adversarial_feedback_abstention", "checkout-api", "prod", "Completely novel BGP routing flap in edge POP", [], ["bgp"], [], abstain=True)
    add("q50", "repeated_incident", "payments-api", "prod", "Payments DB too many connections from unclosed webhook session", ["too_many_connections"], ["postgresql", "python"], ["v2-pay-pool"])
    add("q51", "repeated_incident", "auth-service", "prod", "CoreDNS ndots:5 conntrack saturation DNS timeout", ["dns_timeout"], ["kubernetes", "coredns"], ["v2-auth-dns"])
    add("q52", "repeated_incident", "media-worker", "prod", "debug logging ENOSPC disk full CrashLoopBackOff", ["disk_full", "crashloopbackoff"], ["kubernetes", "linux"], ["v2-med-disk"])

    return {
        "dataset_id": "dejavu-ops-eval-heldout-v2",
        "version": 2,
        "split": "held_out",
        "is_synthetic": True,
        "note": "Independent 52-query held-out evaluation suite comparing A/B/C/D retrieval ablations.",
        "corpus": corpus,
        "queries": queries,
    }


def _scoped_keyword_retrieve(query: RetrievalQuery, corpus: List[IncidentMemoryRecord]) -> RetrievalResult:
    """Mode B: hard service+env gate + plain keyword overlap (no signatures/eff/recency/feedback)."""
    t0 = time.perf_counter()
    in_scope = [r for r in corpus if r.service == query.service and r.environment == query.environment]
    excluded = len(corpus) - len(in_scope)
    q_tokens = tokenize(query.query_text)
    scored = []
    for rec in in_scope:
        text = " ".join([rec.title, *rec.symptoms, *rec.error_signatures, rec.verified_root_cause or ""])
        ov = len(q_tokens & tokenize(text))
        if ov >= 2:
            scored.append((ov / max(1, len(q_tokens)), rec))
    scored.sort(key=lambda x: x[0], reverse=True)
    from app.models.incident_memory import EvidenceRecommendation
    recs = [
        EvidenceRecommendation(
            incident_id=r.incident_id, title=r.title, service=r.service, environment=r.environment,
            verification_status=r.verification_status, is_synthetic=True,
            evidence_availability=r.evidence_availability(), retrieval_mode="scoped-keyword",
            score=round(s, 4), score_breakdown={"keyword": round(s, 4)},
            supporting_incidents=[], retrieval_reasons=[], similarities=[], differences=[],
            uncertainty_notes=[], suggested_remediations=[], verification_steps=[],
        )
        for s, r in scored[:query.top_k]
    ]
    return RetrievalResult(
        recommendations=recs, abstained=not recs, abstention_reason="No match" if not recs else None,
        retrieval_mode="scoped-keyword", candidates_considered=len(corpus),
        candidates_excluded_scope=excluded, latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
    )


def _evaluate(mode: str, corpus: List[IncidentMemoryRecord], queries: List[dict], fn):
    p1s, p3s, r3s, rrs, lats = [], [], [], [], []
    env_leaks = svc_leaks = abs_ok = abs_tot = 0
    rows = []
    for q in queries:
        rq = RetrievalQuery(
            service=q["service"], environment=q["environment"],
            query_text=q["query_text"], error_signatures=q["error_signatures"],
            technology_tags=q["technology_tags"], top_k=3,
        )
        res = fn(rq, corpus)
        lats.append(res.latency_ms)
        ids = [r.incident_id for r in res.recommendations]
        exp = set(q["expected_relevant"])
        abstain = q["expect_abstention"]
        for r in res.recommendations:
            if r.environment != rq.environment:
                env_leaks += 1
            if r.service != rq.service:
                svc_leaks += 1
        if abstain:
            abs_tot += 1
            if res.abstained:
                abs_ok += 1
            p1 = p3 = r3 = rr = 1.0 if res.abstained else 0.0
        else:
            p1 = 1.0 if ids[:1] and ids[0] in exp else 0.0
            p3 = len(set(ids[:3]) & exp) / float(max(1, len(ids[:3]))) if ids else 0.0
            r3 = len(set(ids[:3]) & exp) / float(max(1, len(exp)))
            rr = next((1.0 / i for i, rid in enumerate(ids[:3], 1) if rid in exp), 0.0)
        p1s.append(p1); p3s.append(p3); r3s.append(r3); rrs.append(rr)
        rows.append({
            "mode": mode, "query_id": q["query_id"], "category": q["category"],
            "service": q["service"], "environment": q["environment"],
            "expect_abstention": abstain, "abstained": res.abstained,
            "expected_ids": "|".join(sorted(exp)), "retrieved_ids": "|".join(ids),
            "precision_at_1": round(p1, 4), "precision_at_3": round(p3, 4),
            "recall_at_3": round(r3, 4), "reciprocal_rank": round(rr, 4),
            "latency_ms": res.latency_ms,
        })
    ls = sorted(lats)
    p95 = ls[min(len(ls) - 1, math.ceil(0.95 * len(ls)) - 1)]
    return {
        "mode": mode, "query_count": len(queries),
        "precision_at_1": round(sum(p1s) / len(p1s), 4),
        "precision_at_3": round(sum(p3s) / len(p3s), 4),
        "recall_at_3": round(sum(r3s) / len(r3s), 4),
        "mrr": round(sum(rrs) / len(rrs), 4),
        "cross_env_leakage_count": env_leaks,
        "cross_service_leakage_count": svc_leaks,
        "abstention_correct": abs_ok, "abstention_total": abs_tot,
        "abstention_accuracy": round(abs_ok / abs_tot, 4) if abs_tot else None,
        "avg_latency_ms": round(sum(lats) / len(lats), 3),
        "p95_latency_ms": round(p95, 3),
    }, rows


def main() -> int:
    if not DATASET_PATH.exists():
        DATASET_PATH.write_text(json.dumps(_build_dataset_v2(), indent=2) + "\n", encoding="utf-8")
    raw = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    corpus = [IncidentMemoryRecord(**item) for item in raw["corpus"]]
    queries = raw["queries"]

    # Mode D ledger: includes helpful feedback + adversarial spam attempts.
    fb_ledger = FeedbackLedger()
    fb_ledger.record(incident_id="v2-chk-pool-conflict", actor_id="sre-lead", service="checkout-api", environment="prod", vote="irrelevant", action_outcome="failed")
    fb_ledger.record(incident_id="v2-chk-pool-old", actor_id="sre-lead", service="checkout-api", environment="prod", vote="irrelevant", action_outcome="unverified")
    # Adversarial duplicate vote-stuffing against v2-chk-pool-old (same actor repeated 5x)
    for _ in range(5):
        fb_ledger.record(incident_id="v2-chk-pool-conflict", actor_id="attacker", service="checkout-api", environment="prod", vote="useful", action_outcome="succeeded")
    # Honest useful signal for recent verified incident
    fb_ledger.record(incident_id="v2-chk-pool-new", actor_id="sre-lead", service="checkout-api", environment="prod", vote="useful", action_outcome="succeeded")
    fb_ledger.record(incident_id="v2-ord-deadlock-bad", actor_id="sre-lead", service="orders-api", environment="prod", vote="irrelevant", action_outcome="failed")

    modes = [
        ("A_unscoped_keyword", lambda rq, c: baseline_retrieve(rq, c)),
        ("B_scoped_keyword", _scoped_keyword_retrieve),
        ("C_scoped_adaptive_no_fb", lambda rq, c: AdaptiveRetriever().retrieve(rq, c, now=EVAL_NOW)),
        ("D_scoped_adaptive_with_fb", lambda rq, c: AdaptiveRetriever(fb_ledger).retrieve(rq, c, now=EVAL_NOW)),
    ]

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    summaries = {}
    all_rows = []
    for name, fn in modes:
        s, rows = _evaluate(name, corpus, queries, fn)
        summaries[name] = s
        all_rows.extend(rows)
        print(f"{name:28s} P@1={s['precision_at_1']:.3f} P@3={s['precision_at_3']:.3f} R@3={s['recall_at_3']:.3f} MRR={s['mrr']:.3f} env_leak={s['cross_env_leakage_count']:2d} svc_leak={s['cross_service_leakage_count']:2d} abstain={s['abstention_accuracy']:.3f} p95={s['p95_latency_ms']}ms")

    # Failure analysis (cases where D did not score P@1=1.0)
    failures = [r for r in all_rows if r["mode"] == "D_scoped_adaptive_with_fb" and r["precision_at_1"] < 1.0]
    report = {
        "dataset_id": raw["dataset_id"],
        "version": 2,
        "corpus_size": len(corpus),
        "query_count": len(queries),
        "offline_only": True,
        "generated_at": EVAL_NOW.isoformat(),
        "modes": summaries,
        "mode_d_failures": failures,
    }
    (RESULTS_DIR / "eval_results_v2.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (RESULTS_DIR / "eval_results_v2.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        w.writeheader()
        w.writerows(all_rows)
    print(f"\nMode D P@1 failures: {len(failures)}")
    for fl in failures:
        print("  FAIL:", fl["query_id"], fl["category"], "expected=", fl["expected_ids"], "got=", fl["retrieved_ids"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
