# Incident Memory Architecture — DejaVu Ops (Phase 2)

**Model location:** [backend/app/models/incident_memory.py](backend/app/models/incident_memory.py)  
**Retrieval engine:** [backend/app/services/adaptive_retrieval.py](backend/app/services/adaptive_retrieval.py)  
**API routes:** [backend/app/routes/intelligence.py](backend/app/routes/intelligence.py)

---

## Core Design Principle

**Never conflate confirmed operational facts with model-generated speculation.**

Every `IncidentMemoryRecord` strictly separates:

| Field Group | Fields | Trust Level |
| --- | --- | --- |
| Identity & Scope | `incident_id`, `title`, `service`, `environment` | Normalized lowercase; hard isolation boundary |
| Observed Signals | `symptoms`, `error_signatures`, `technology_tags` | Normalized tokens / regex-extracted signatures |
| Confirmed Facts | `verified_root_cause`, `recovery_outcome`, `verified_allocation`, `verified_allocation_source` | Only populated when backed by human/telemetry verification |
| Speculation (Isolated) | `model_hypotheses` | Explicitly flagged as unverified in `uncertainty_notes` |
| Actions & Outcomes | `remediation_actions` (`action`, `status`: `succeeded \| failed \| unverified`, `outcome_summary`, `verified`) | Feeds effectiveness signal in `[-0.5, 1.0]` |
| Evidence & Provenance | `evidence_references` (`ref_id`, `kind`, `summary`, `url`, `verified`), `provenance` (`source_system`, `author`, `source_url`, `recorded_at`, `is_synthetic`), `verification_status` | Drives `evidence_availability()` (`complete \| partial \| missing`) |
| Optional Vector | `embedding`, `embedding_model`, `embedding_is_semantic` | Only compared when `embedding_model` matches AND both are semantic |

## Isolation Guarantees

1. **Scope normalization:** Pydantic field validators strip and lowercase `service` and `environment`, rejecting empty strings.
2. **Hard retrieval gate:** Candidates with differing `service` or `environment` are excluded **before** scoring (never softly down-weighted).
3. **Technology guard:** When both query and candidate declare `technology_tags`, disjoint tag sets exclude the candidate.
4. **Vector space hygiene:** Embeddings are never compared across models or between lexical hash vectors and semantic vectors.
5. **No heavyweight vector DB:** Existing Supabase Postgres + pgvector (`768d`) remains the durable store; offline deterministic evaluation runs purely in Python with sub-millisecond p95 latency.
