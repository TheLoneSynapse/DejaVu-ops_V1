"""Adaptive incident retrieval with bounded, reversible feedback ranking.

Important honesty note:
This module implements deterministic multi-signal information retrieval with
bounded human-feedback score adjustments. It does NOT perform model training
or claim autonomous self-learning.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import re
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Literal, Optional, Sequence
from uuid import uuid4

from ..models.incident_memory import (
    EvidenceRecommendation,
    IncidentMemoryRecord,
    RemediationStatus,
    RetrievalQuery,
)

# Stop words kept concise and domain-calibrated so technical terms carry signal.
STOP_WORDS = frozenset(
    "the and for with from this that have has will was were are not into when "
    "before after service incident action proposed please would should could "
    "production prod staging dev deploy deployment application app server new "
    "current previous same our their using change update run check during "
    "errors error issue failure failed".split()
)

# Known high-signal operational error signatures (normalized lowercase).
ERROR_SIGNATURE_PATTERNS = (
    re.compile(r"\bhttp[\s_-]?50[0234]\b", re.I),
    re.compile(r"\bexit[\s_-]?code[\s_-]?137\b", re.I),
    re.compile(r"\boom[\s_-]?killed\b", re.I),
    re.compile(r"\bconnection[\s_-]?pool[\s_-]?exhaust(?:ed|ion)\b", re.I),
    re.compile(r"\btoo[\s_-]?many[\s_-]?connections\b", re.I),
    re.compile(r"\bpool[\s_-]?timeout\b", re.I),
    re.compile(r"\bretry[\s_-]?storm\b", re.I),
    re.compile(r"\bmax[\s_-]?surge\b", re.I),
    re.compile(r"\bdb[\s_-]?pool[\s_-]?size\b", re.I),
    re.compile(r"\beconnrefused\b", re.I),
    re.compile(r"\bdeadlock\b", re.I),
    re.compile(r"\bcircuit[\s_-]?breaker\b", re.I),
    re.compile(r"\bcert(?:ificate)?[\s_-]?expired\b", re.I),
    re.compile(r"\bdns[\s_-]?timeout\b", re.I),
    re.compile(r"\bcrashloopbackoff\b", re.I),
    re.compile(r"\bimagepullbackoff\b", re.I),
    re.compile(r"\bmemory[\s_-]?limit\b", re.I),
    re.compile(r"\bdisk[\s_-]?full\b", re.I),
    re.compile(r"\bsqlstate[\s:_-]*[0-9a-z]{5}\b", re.I),
    re.compile(r"\brate[\s_-]?limit(?:ed|ing)?\b", re.I),
    re.compile(r"\b429\b"),
    re.compile(r"\btls[\s_-]?handshake\b", re.I),
    re.compile(r"\bschema[\s_-]?mismatch\b", re.I),
    re.compile(r"\bnull[\s_-]?pointer\b", re.I),
    re.compile(r"\bsegfault\b", re.I),
)

# Weights when semantic embeddings are unavailable (sum of base signals = 0.85;
# effectiveness + recency add up to 0.15; feedback is bounded separately).
WEIGHTS_OFFLINE = {
    "keyword": 0.45,
    "error_signature": 0.40,
    "semantic": 0.00,
    "effectiveness": 0.10,
    "recency": 0.05,
}

# Weights when compatible semantic embeddings are available.
WEIGHTS_SEMANTIC = {
    "keyword": 0.25,
    "error_signature": 0.30,
    "semantic": 0.30,
    "effectiveness": 0.10,
    "recency": 0.05,
}

# Feedback adjustment is strictly bounded so human votes can re-order genuine
# candidates without ever overriding hard scope gates or abstention thresholds.
FEEDBACK_MAX_ADJUSTMENT = 0.25
FEEDBACK_MIN_ADJUSTMENT = -0.25
VOTE_DELTA_USEFUL = 0.12
VOTE_DELTA_IRRELEVANT = -0.15
OUTCOME_DELTA = {
    "succeeded": 0.08,
    "unverified": 0.00,
    "failed": -0.08,
}


def tokenize(text: str) -> set[str]:
    return {
        tok for tok in re.findall(r"[a-z][a-z0-9_]{2,}", (text or "").lower())
        if tok not in STOP_WORDS
    }


def extract_error_signatures(text: str) -> set[str]:
    raw = text or ""
    found: set[str] = set()
    for pat in ERROR_SIGNATURE_PATTERNS:
        for m in pat.finditer(raw):
            found.add(re.sub(r"[\s_-]+", "_", m.group(0).strip().lower()))
    return found


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if not norm_a or not norm_b:
        return 0.0
    return max(0.0, min(1.0, sum(x * y for x, y in zip(a, b)) / (norm_a * norm_b)))


def _recency_score(record: IncidentMemoryRecord, now: Optional[datetime] = None) -> float:
    ts = record.resolved_at or record.occurred_at
    if ts is None:
        return 0.25  # Unknown date receives neutral-low score, never penalized to 0.
    ref = now or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (ref - ts).total_seconds() / 86400.0)
    # 90-day half-life decay
    return round(0.5 ** (age_days / 90.0), 4)


@dataclass
class FeedbackEntry:
    feedback_id: str
    incident_id: str
    actor_id: str
    service: str
    environment: str
    vote: Literal["useful", "irrelevant"]
    action_outcome: Literal["succeeded", "unverified", "failed"] = "unverified"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    reverted: bool = False
    superseded_by: Optional[str] = None


class FeedbackStorageError(RuntimeError):
    """Raised when durable feedback storage is corrupted or unwritable.

    Never silently discards or overwrites feedback history.
    """


class FeedbackLedger:
    """Append-only, duplicate-safe, reversible, optionally durable feedback store.

    - Enforces ONE active vote per `(incident_id, service, environment, actor_id)`
      so duplicate submissions cannot stuff rankings.
    - Scopes votes strictly to `(service, environment)` so feedback in one
      environment never leaks into another.
    - Caps net adjustment to `[FEEDBACK_MIN_ADJUSTMENT, FEEDBACK_MAX_ADJUSTMENT]`.
    - Supports full reversal via `revert()`.
    - When `storage_path` is provided, writes atomically (temp file + fsync +
      os.replace) under thread + advisory file locks so feedback survives restarts.
    """

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        self._entries: Dict[str, FeedbackEntry] = {}
        self._storage_path: Optional[Path] = Path(storage_path) if storage_path else None
        self._lock = threading.RLock()
        if self._storage_path is not None:
            self._load_locked()

    def _lockfile_path(self) -> Path:
        assert self._storage_path is not None
        return self._storage_path.with_suffix(self._storage_path.suffix + ".lock")

    def _load_locked(self) -> None:
        if self._storage_path is None or not self._storage_path.exists():
            return
        try:
            raw = self._storage_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("entries"), list):
                raise FeedbackStorageError(
                    f"Corrupted feedback ledger format in {self._storage_path.name}; refusing to overwrite."
                )
            loaded: Dict[str, FeedbackEntry] = {}
            for item in data["entries"]:
                entry = FeedbackEntry(**item)
                loaded[entry.feedback_id] = entry
            self._entries = loaded
        except FeedbackStorageError:
            raise
        except Exception as exc:
            raise FeedbackStorageError(
                f"Failed to load feedback ledger from {self._storage_path.name}: {exc.__class__.__name__}"
            ) from exc

    def _persist_locked(self) -> None:
        if self._storage_path is None:
            return
        try:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "schema_version": 1,
                "entries": [asdict(e) for e in self._entries.values()],
            }
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{self._storage_path.name}.",
                suffix=".tmp",
                dir=str(self._storage_path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, indent=2, sort_keys=True)
                    fh.write("\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, self._storage_path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except OSError as exc:
            raise FeedbackStorageError(
                f"Failed to persist feedback ledger: {exc.__class__.__name__}"
            ) from exc

    def _with_file_lock(self, fn):
        with self._lock:
            if self._storage_path is None:
                return fn()
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            with self._lockfile_path().open("a+", encoding="utf-8") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                try:
                    self._load_locked()
                    return fn()
                finally:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def record(
        self,
        *,
        incident_id: str,
        actor_id: str,
        service: str,
        environment: str,
        vote: Literal["useful", "irrelevant"],
        action_outcome: Literal["succeeded", "unverified", "failed"] = "unverified",
    ) -> tuple[FeedbackEntry, bool]:
        """Record feedback durably. Returns `(entry, is_duplicate)`."""
        norm_actor = (actor_id or "").strip().lower()
        norm_service = (service or "").strip().lower()
        norm_env = (environment or "").strip().lower()
        if not norm_actor:
            raise ValueError("actor_id is required for feedback provenance")
        if vote not in ("useful", "irrelevant"):
            raise ValueError("vote must be 'useful' or 'irrelevant'")
        if action_outcome not in OUTCOME_DELTA:
            raise ValueError("action_outcome must be 'succeeded', 'unverified', or 'failed'")

        def _op():
            existing = self._find_active(incident_id, norm_service, norm_env, norm_actor)
            if existing:
                if existing.vote == vote and existing.action_outcome == action_outcome:
                    return existing, True
                new_id = f"fb-{uuid4().hex[:12]}"
                prev_superseded = existing.superseded_by
                existing.superseded_by = new_id
            else:
                new_id = f"fb-{uuid4().hex[:12]}"
                prev_superseded = None

            entry = FeedbackEntry(
                feedback_id=new_id,
                incident_id=incident_id,
                actor_id=norm_actor,
                service=norm_service,
                environment=norm_env,
                vote=vote,
                action_outcome=action_outcome,
            )
            self._entries[new_id] = entry
            try:
                self._persist_locked()
            except Exception:
                # Roll back in-memory state so caller never sees unpersisted write.
                self._entries.pop(new_id, None)
                if existing:
                    existing.superseded_by = prev_superseded
                raise
            return entry, False

        return self._with_file_lock(_op)

    def revert(self, feedback_id: str) -> bool:
        """Reverse a feedback entry so it no longer influences ranking."""
        def _op():
            entry = self._entries.get(feedback_id)
            if not entry or entry.reverted:
                return False
            entry.reverted = True
            try:
                self._persist_locked()
            except Exception:
                entry.reverted = False
                raise
            return True

        return self._with_file_lock(_op)

    def active_for(self, incident_id: str, service: str, environment: str) -> List[FeedbackEntry]:
        ns = service.strip().lower()
        ne = environment.strip().lower()

        def read():
            return [
                e for e in self._entries.values()
                if not e.reverted
                and e.superseded_by is None
                and e.incident_id == incident_id
                and e.service == ns
                and e.environment == ne
            ]

        return self._with_file_lock(read)

    def adjustment_for(self, incident_id: str, service: str, environment: str) -> tuple[float, int]:
        """Compute bounded net ranking delta and active vote count."""
        votes = self.active_for(incident_id, service, environment)
        if not votes:
            return 0.0, 0
        raw = 0.0
        for v in votes:
            raw += VOTE_DELTA_USEFUL if v.vote == "useful" else VOTE_DELTA_IRRELEVANT
            raw += OUTCOME_DELTA[v.action_outcome]
        bounded = max(FEEDBACK_MIN_ADJUSTMENT, min(FEEDBACK_MAX_ADJUSTMENT, raw))
        return round(bounded, 4), len(votes)

    def all_entries(self) -> List[FeedbackEntry]:
        return self._with_file_lock(lambda: list(self._entries.values()))

    def _find_active(
        self, incident_id: str, service: str, environment: str, actor_id: str
    ) -> Optional[FeedbackEntry]:
        for e in self._entries.values():
            if (
                not e.reverted
                and e.superseded_by is None
                and e.incident_id == incident_id
                and e.service == service
                and e.environment == environment
                and e.actor_id == actor_id
            ):
                return e
        return None


@dataclass
class RetrievalResult:
    recommendations: List[EvidenceRecommendation]
    abstained: bool
    abstention_reason: Optional[str]
    retrieval_mode: str
    candidates_considered: int
    candidates_excluded_scope: int
    latency_ms: float


def _record_text(record: IncidentMemoryRecord) -> str:
    parts = [
        record.title,
        " ".join(record.symptoms),
        " ".join(record.error_signatures),
        record.verified_root_cause or "",
        " ".join(r.action for r in record.remediation_actions),
        record.recovery_outcome or "",
    ]
    return "\n".join(parts)


def baseline_retrieve(
    query: RetrievalQuery,
    corpus: Sequence[IncidentMemoryRecord],
) -> RetrievalResult:
    """Naive keyword-only baseline (intentionally unscoped, no error signatures/feedback).

    Used strictly inside the offline evaluation harness for honest A/B comparison.
    """
    t0 = time.perf_counter()
    q_tokens = tokenize(query.query_text + " " + " ".join(query.symptoms))
    scored = []
    for rec in corpus:
        doc_tokens = tokenize(_record_text(rec))
        overlap = len(q_tokens & doc_tokens)
        if overlap > 0:
            score = overlap / max(1, len(q_tokens))
            scored.append((score, rec, sorted(q_tokens & doc_tokens)))
    scored.sort(key=lambda x: x[0], reverse=True)
    recs = [
        EvidenceRecommendation(
            incident_id=r.incident_id,
            title=r.title,
            service=r.service,
            environment=r.environment,
            verification_status=r.verification_status,
            is_synthetic=r.provenance.is_synthetic,
            evidence_availability=r.evidence_availability(),
            retrieval_mode="baseline-keyword-unscoped",
            score=round(s, 4),
            score_breakdown={"keyword": round(s, 4)},
            supporting_incidents=[{"incident_id": r.incident_id, "title": r.title, "scope": f"{r.service}/{r.environment}"}],
            retrieval_reasons=[f"Keyword overlap: {', '.join(terms[:8])}"],
            similarities=[f"Shared terms: {', '.join(terms[:6])}"],
            differences=[],
            uncertainty_notes=["Baseline mode: no scope gate, no error-signature weighting, no feedback."],
            suggested_remediations=[{"action": a.action, "status": a.status.value} for a in r.remediation_actions],
            verification_steps=[],
        )
        for s, r, terms in scored[: query.top_k]
    ]
    elapsed = (time.perf_counter() - t0) * 1000.0
    return RetrievalResult(
        recommendations=recs,
        abstained=not recs,
        abstention_reason="No keyword overlap found" if not recs else None,
        retrieval_mode="baseline-keyword-unscoped",
        candidates_considered=len(corpus),
        candidates_excluded_scope=0,
        latency_ms=round(elapsed, 3),
    )


class AdaptiveRetriever:
    """Strictly scoped, multi-signal, feedback-informed incident retriever."""

    def __init__(self, feedback_ledger: Optional[FeedbackLedger] = None):
        self.feedback = feedback_ledger or FeedbackLedger()

    def retrieve(
        self,
        query: RetrievalQuery,
        corpus: Sequence[IncidentMemoryRecord],
        *,
        now: Optional[datetime] = None,
    ) -> RetrievalResult:
        t0 = time.perf_counter()
        q_text = "\n".join([query.query_text, " ".join(query.symptoms), " ".join(query.error_signatures)])
        ignored = tokenize(f"{query.service} {query.environment}")
        q_tokens = tokenize(q_text) - ignored
        q_sigs = set(query.error_signatures) | extract_error_signatures(q_text)
        q_tech = set(query.technology_tags)

        # Precompute IDF over scope-matching corpus so generic words downweight naturally.
        in_scope: List[IncidentMemoryRecord] = []
        excluded_scope = 0
        for rec in corpus:
            if rec.service != query.service or rec.environment != query.environment:
                excluded_scope += 1
                continue
            r_tech = set(rec.technology_tags)
            if q_tech and r_tech and not (q_tech & r_tech):
                excluded_scope += 1
                continue
            in_scope.append(rec)

        if not in_scope:
            return RetrievalResult(
                recommendations=[],
                abstained=True,
                abstention_reason=f"No historical incidents match scope {query.service}/{query.environment}.",
                retrieval_mode="offline-deterministic",
                candidates_considered=len(corpus),
                candidates_excluded_scope=excluded_scope,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )

        doc_tokens_list = [tokenize(_record_text(r)) - ignored for r in in_scope]
        n_docs = len(in_scope)
        df: Dict[str, int] = {}
        for dt in doc_tokens_list:
            for tok in dt:
                df[tok] = df.get(tok, 0) + 1

        def idf(tok: str) -> float:
            return math.log((1 + n_docs) / (1 + df.get(tok, 0))) + 1.0

        q_weight_total = sum(idf(t) for t in q_tokens) or 1.0
        used_semantic = False
        scored: List[tuple[float, IncidentMemoryRecord, Dict[str, float], List[str], List[str], List[str], List[str], List[str], float, int]] = []

        for rec, d_tokens in zip(in_scope, doc_tokens_list):
            shared_terms = sorted(q_tokens & d_tokens)
            kw_score = sum(idf(t) for t in shared_terms) / q_weight_total
            # Normalize into [0, 1]
            kw_score = min(1.0, kw_score)

            r_sigs = set(rec.error_signatures) | extract_error_signatures(_record_text(rec))
            shared_sigs = sorted(q_sigs & r_sigs)
            if q_sigs:
                sig_score = len(shared_sigs) / len(q_sigs)
            else:
                sig_score = 0.0

            compatible_sem = (
                query.embedding_is_semantic
                and rec.embedding_is_semantic
                and bool(query.embedding_model)
                and query.embedding_model == rec.embedding_model
                and bool(query.query_embedding)
                and bool(rec.embedding)
            )
            if compatible_sem:
                used_semantic = True
                sem_score = cosine_similarity(query.query_embedding, rec.embedding)
                weights = WEIGHTS_SEMANTIC
            else:
                sem_score = 0.0
                weights = WEIGHTS_OFFLINE

            # Hard evidence gate BEFORE feedback/recency/effectiveness:
            # Feedback alone must NEVER promote an unrelated incident.
            base_evidence = (
                weights["keyword"] * kw_score
                + weights["error_signature"] * sig_score
                + weights["semantic"] * sem_score
            )
            # Normalize base evidence to [0, 1] relative to max possible base weight.
            max_base = weights["keyword"] + weights["error_signature"] + weights["semantic"]
            normalized_evidence = base_evidence / max_base if max_base else 0.0
            if normalized_evidence < query.min_evidence_score:
                continue

            # Require concrete lexical/signature/semantic anchor to prevent noise matches.
            if not shared_sigs and len(shared_terms) < 2 and not compatible_sem:
                continue

            eff_raw = rec.effectiveness_score()  # [-0.5, 1.0]
            eff_norm = max(0.0, min(1.0, (eff_raw + 0.5) / 1.5))
            rec_score = _recency_score(rec, now=now)
            fb_delta, fb_count = self.feedback.adjustment_for(
                rec.incident_id, query.service, query.environment
            )

            total = (
                base_evidence
                + weights["effectiveness"] * eff_norm
                + weights["recency"] * rec_score
                + fb_delta
            )
            total = max(0.0, round(total, 4))

            breakdown = {
                "keyword": round(kw_score, 4),
                "error_signature": round(sig_score, 4),
                "semantic": round(sem_score, 4),
                "base_evidence": round(normalized_evidence, 4),
                "effectiveness": round(eff_raw, 4),
                "recency": round(rec_score, 4),
                "feedback_adjustment": round(fb_delta, 4),
            }

            reasons = []
            if shared_sigs:
                reasons.append(f"Matched error signatures: {', '.join(shared_sigs)}")
            if shared_terms:
                reasons.append(f"Matched technical terms: {', '.join(shared_terms[:8])}")
            if compatible_sem:
                reasons.append(f"Compatible semantic similarity ({rec.embedding_model})")
            if fb_count:
                reasons.append(f"Adjusted by {fb_count} scoped team feedback vote(s) (delta={fb_delta:+.2f})")

            similarities = []
            if shared_sigs:
                similarities.append(f"Shared signatures: {', '.join(shared_sigs)}")
            if shared_terms:
                similarities.append(f"Shared terms: {', '.join(shared_terms[:6])}")
            if q_tech and set(rec.technology_tags):
                overlap_tech = sorted(q_tech & set(rec.technology_tags))
                if overlap_tech:
                    similarities.append(f"Shared technologies: {', '.join(overlap_tech)}")

            differences = []
            q_only_sigs = sorted(q_sigs - r_sigs)
            if q_only_sigs:
                differences.append(f"Query has signatures absent from history: {', '.join(q_only_sigs)}")
            r_only_sigs = sorted(r_sigs - q_sigs)
            if r_only_sigs:
                differences.append(f"Historical incident also involved: {', '.join(r_only_sigs)}")
            r_only_tech = sorted(set(rec.technology_tags) - q_tech) if q_tech else []
            if r_only_tech:
                differences.append(f"Historical incident involved extra tech: {', '.join(r_only_tech)}")

            uncertainty = []
            if not compatible_sem:
                uncertainty.append("Offline deterministic retrieval (no compatible semantic embeddings).")
            if not rec.verified_root_cause:
                uncertainty.append("Historical root cause is unverified.")
            if rec.model_hypotheses and not rec.verified_root_cause:
                uncertainty.append("Only model-generated hypotheses exist; verify before acting.")
            if not rec.recovery_outcome:
                uncertainty.append("Recovery outcome not recorded.")
            if not rec.evidence_references:
                uncertainty.append("No supporting evidence references attached.")
            if rec.provenance.is_synthetic:
                uncertainty.append("SYNTHETIC fixture record — not a real production incident.")

            scored.append((
                total, rec, breakdown, reasons, similarities, differences, uncertainty,
                shared_sigs, fb_delta, fb_count,
            ))

        scored.sort(key=lambda item: (item[0], item[2]["base_evidence"]), reverse=True)
        mode = "semantic+adaptive" if used_semantic else "offline-deterministic"

        recommendations: List[EvidenceRecommendation] = []
        for total, rec, breakdown, reasons, sims, diffs, uncert, _, fb_delta, fb_count in scored[: query.top_k]:
            remediations = [
                {
                    "action": a.action,
                    "status": a.status.value,
                    "outcome_summary": a.outcome_summary,
                    "verified": str(a.verified).lower(),
                }
                for a in rec.remediation_actions
            ]
            steps = []
            for ref in rec.evidence_references[:3]:
                steps.append(f"Verify evidence ({ref.kind}): {ref.summary}")
            if not steps:
                steps.append("Gather live metrics, logs, and recent deployment diff before executing any action.")
            if rec.verified_allocation is not None:
                steps.append(
                    f"Confirm current verified allocation ({rec.verified_allocation}) still matches capacity review."
                )

            recommendations.append(
                EvidenceRecommendation(
                    incident_id=rec.incident_id,
                    title=rec.title,
                    service=rec.service,
                    environment=rec.environment,
                    advisory_only=True,
                    requires_human_approval=True,
                    verification_status=rec.verification_status,
                    is_synthetic=rec.provenance.is_synthetic,
                    evidence_availability=rec.evidence_availability(),
                    retrieval_mode=mode,
                    score=total,
                    score_breakdown=breakdown,
                    supporting_incidents=[
                        {
                            "incident_id": rec.incident_id,
                            "title": rec.title,
                            "scope": f"{rec.service}/{rec.environment}",
                            "status": rec.verification_status.value,
                        }
                    ],
                    retrieval_reasons=reasons,
                    similarities=sims,
                    differences=diffs,
                    uncertainty_notes=uncert,
                    suggested_remediations=remediations,
                    verification_steps=steps,
                    feedback_net_adjustment=fb_delta,
                    feedback_vote_count=fb_count,
                )
            )

        elapsed = (time.perf_counter() - t0) * 1000.0
        abstained = len(recommendations) == 0
        reason = (
            f"No in-scope incident met minimum evidence threshold ({query.min_evidence_score:.2f}); abstaining."
            if abstained else None
        )
        return RetrievalResult(
            recommendations=recommendations,
            abstained=abstained,
            abstention_reason=reason,
            retrieval_mode=mode,
            candidates_considered=len(corpus),
            candidates_excluded_scope=excluded_scope,
            latency_ms=round(elapsed, 3),
        )
