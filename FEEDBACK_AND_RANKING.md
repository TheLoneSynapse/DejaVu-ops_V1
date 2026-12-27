# Feedback & Ranking Design — DejaVu Ops (Phase 2)

**Implementation:** `FeedbackLedger` in [backend/app/services/adaptive_retrieval.py](backend/app/services/adaptive_retrieval.py)  
**API:** `POST /api/intelligence/feedback`, `POST /api/intelligence/feedback/{feedback_id}/revert` (`ADMIN_API_TOKEN`)

> **Honesty note:** This is **bounded, feedback-informed deterministic re-ranking**, **NOT** model training, fine-tuning, or autonomous self-learning.

---

## How Feedback Adjusts Rankings

Each active feedback entry carries:
- `feedback_id`, `incident_id`, `actor_id` (provenance)
- `service`, `environment` (hard isolation scope)
- `vote`: `useful` (`+0.12`) | `irrelevant` (`-0.15`)
- `action_outcome`: `succeeded` (`+0.08`) | `unverified` (`0.00`) | `failed` (`-0.08`)
- `created_at`, `reverted`, `superseded_by`

Total net adjustment per `(incident_id, service, environment)` is strictly clamped to **`[-0.25, +0.25]`**.

## Safeguards Against Manipulation & Drift

1. **Duplicate protection:** One active vote per `(incident_id, service, environment, actor_id)`. Repeating the identical vote returns `duplicate: true` without increasing score. Changing a vote marks the old record `superseded_by` so only the latest counts.
2. **Hard bound:** Even 10+ actors voting `useful + succeeded` cannot exceed `+0.25` (or `-0.25` negative).
3. **Abstention bypass blocked:** Feedback applies **only after** a candidate passes the hard `(service, environment)` gate and `min_evidence_score` threshold. No amount of voting can surface an unrelated incident.
4. **Scope isolation:** Feedback recorded for `checkout-api/prod` never affects `checkout-api/staging` or `billing-api/prod`.
5. **Reversibility:** `POST /api/intelligence/feedback/{feedback_id}/revert` (requires `ADMIN_API_TOKEN`) marks the entry `reverted=True`, immediately restoring the exact prior ranking.

## Persistence Note

- Current `intelligence.py` uses an in-process `FeedbackLedger` for offline/API execution.
- Production persistence aligns with `experience_advisories` JSONB payload (migration `009`) and `010_security_rls_hardening.sql` (`service_role` only). Durable wiring across worker restarts is tracked in Phase 3.
