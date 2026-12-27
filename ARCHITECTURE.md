# Architecture — DejaVu Ops (Phase 1)

**Branch:** `engineering/security-hardening`  
**Status:** Verified offline via unit, regression, integration, security, CLI, and frontend build checks (no external inference or live Supabase).

---

## High-Level Component Boundaries

```mermaid
flowchart TD
  subgraph Clients["Clients (Untrusted)"]
    UI["React SPA (Vite)"]
    Cap["Local Screen Capture Agent"]
    Slack["Async Slack Socket Mode Sidecar"]
    CLI["dejavu_guardrail.py CLI / GitHub Actions"]
  end

  subgraph API["FastAPI Backend (Fail-Closed Auth: security.py)"]
    Sec["Auth & Origin Gate"]
    RT["Shared Runtime Singletons (services/runtime.py)"]
    EP["EventPipeline"]
    Adv["ExperienceAdvisor"]
    WS["WarningSystem"]
    Pred["CascadePredictionService"]
    PM["PostMortemEngine"]
    GR["Pure Guardrail Evaluator (guardrails/)"]
    Notif["NotificationDispatcher"]
  end

  subgraph Stores["Persistence & Memory"]
    SB[("Supabase Postgres + pgvector (768d)")]
    HS[("Hindsight Memory Bank (optional)")]
    Rules[".dejavu/rules/*.json (CI authority)")]
  end

  UI -->|"Bearer token / JSON body / WS subprotocol"| Sec
  Cap -->|"Local OCR+redaction -> JSON POST"| Sec
  Slack -->|"AsyncApp + bounded url_private"| EP
  CLI -->|"X-Notification-Secret / env var"| Sec
  Sec --> RT
  RT --> EP
  EP --> SB
  EP -->|"Credential-redacted, strict tag scope"| HS
  EP --> Adv
  EP --> WS
  EP --> Pred
  RT --> PM
  Adv --> SB
  Notif --> SB
  GR --> Rules
```

---

## Complete Incident Lifecycle

1. **Ingestion:** `POST /api/events/text` (JSON body), `POST /api/events/image` (10 MiB cap + magic-byte validation + OCR/redaction), local capture agent (local OCR/redaction → JSON body), or async Slack listener (`AsyncApp` + HTTPS Slack-host `url_private` download).
2. **Normalization & Validation:** Pydantic request models enforce UUIDs, enums, length limits, and strict `rule_id` regexes (`^[a-z0-9][a-z0-9-]{0,63}$`).
3. **Persistence & Event Extraction:** `EventPipeline` calls `GeminiService` (with deterministic heuristic fallback if unavailable) and `EmbeddingService` (768d, explicit lexical fallback label when API down), persisting via `IncidentMemory` (lazy `SUPABASE_SERVICE_KEY` singleton).
4. **Memory Retrieval (Strictly Scoped):**
   - `HindsightMemoryService`: credential-redacted retain/recall/reflect with `tags_match="all_strict"` (cloud) and all-tag filtering (local fallback). `event_pipeline._recall_from_hindsight()` skips recall unless both `service` and `environment` scope are configured.
   - `ExperienceAdvisor`: exact normalized `service`/`environment` match, disjoint `technology_tags` exclusion, content-digest invalidation, TOCTOU re-check before emit.
   - `WarningSystem`: pgvector cosine search (excluding current incident) with fallback to recent 120 actions.
5. **Reasoning & Forecasts:** `CascadePredictionService._store_and_broadcast()` persists and returns the saved `Prediction`, broadcasting via WebSocket. Failures yield honest manual-inspection text (no hardcoded MySQL commands).
6. **Recommendation & Feedback:** Advisory matches persist in `experience_advisories` (migration `009`), support shared `Useful`/`Irrelevant` feedback, and never auto-promote to blocking rules.
7. **Post-Mortem Generation:** `PostMortemEngine._collect_warnings()` excludes the current incident and matches `GeminiService.generate_post_mortem()` warning keys (`action`, `similarity`).
8. **Guardrail Drafting, Review & Enforcement (Separate Deterministic Path):**
   - Experience → draft rule (`db_pool_size <= verified_allocation_required`, never fabricated `<= N/A`).
   - Admin adopts reviewed rule (`ADMIN_API_TOKEN`) into `.dejavu/rules/<rule_id>.v<N>.json` (strict path + symlink containment).
   - GitHub Actions checks declared manifests from the **trusted base branch** with zero LLM involvement.
9. **Notifications:** Authenticated CI ingest (`X-Notification-Secret`) → durable `notification_events` & `notification_deliveries` (idempotent IDs, retries, 60s `claimed_until` leases, cached Supabase client).

---

## Responsibility Matrix: Supabase vs. Hindsight

| Concern | Supabase (Authoritative System of Record) | Hindsight (Advisory Agent Memory) |
| --- | --- | --- |
| Role | Durable relational + vector storage (`incidents`, `events`, `post_mortems`, `predictions`, `experiences`, `experience_*`, `notification_*`) | Temporal semantic memory (`aretain` / `arecall` / `areflect`) for advisory context |
| Schema / Migration | `001`–`010` SQL (`vector(768)` in `001`; RLS locked to `service_role` in `010`) | Bank `dejavu-ops`, tagged with `incident:*`, `event_type:*`, `service:*`, `env:*` |
| Failure Mode | Explicit HTTP `503` — **never** fakes durable save | Returns `retained: False, persisted: False, cached: True, mode: "unavailable"` on remote write failure; local fallback is clearly labelled `local-fallback` |
| Authority | Source of truth for timelines, approvals, feedback, notifications | Advisory only; never enforces CI rules |
| Privacy Boundary | `service_role` only on backend after migration `010` | Credential regex redaction runs before retain/recall; strict `all_strict` tag matching |

---

## Data Classification States

| State | Meaning | Returned As |
| --- | --- | --- |
| **Persisted** | Confirmed saved in Supabase or Hindsight Cloud | `persisted: true`, `mode: "hindsight"` / `storage_mode: "database"` |
| **Cached (ephemeral)** | Stored in process memory only (offline demo or failed remote write) | `persisted: false`, `cached: true`, `mode: "local-fallback"` / `storage_mode: "temporary local memory"` |
| **Synthetic** | Seeded fixture or demo replay data | `is_synthetic: true`, `[SYNTHETIC DEMO]` prediction prefix |
| **Unavailable** | Remote service/DB failed or secret unconfigured | HTTP `503`, `mode: "unavailable"`, `retained: false` |

---

## Key Consolidations & Remaining Technical Debt

- **Consolidated in Phase 1:** `backend/app/services/runtime.py` eliminates the split-brain module-level `IncidentMemory`/`EventPipeline`/`CascadePredictionService`/`PostMortemEngine` instances across `incidents`, `events`, `postmortems`, `predictions`, and `demo` routers.
- **Cached DB client:** `notification_storage.py` caches the Supabase client by `(url, key)` instead of rebuilding it on every query.
- **Honest remaining debt (queued for Phase 2/3):**
  - `google-generativeai` EOL SDK → migrate to `google-genai`.
  - `App.jsx` remains a large single file (deferred per no-UI-redesign constraint).
  - Multi-worker WebSocket pub/sub broker (Redis/Postgres LISTEN-NOTIFY) not yet added.
  - `WarningSystem` in-memory `_warning_history` / `_co_responder_fired` should move to DB for multi-replica HA.
  - `imported_experiences` table (`006`) and unused frontend components (`ParticleField`, `PredictionBar`, `ReasoningCanvas`) remain for Phase 2 cleanup.
