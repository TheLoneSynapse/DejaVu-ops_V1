# Framework Architecture — DejaVu Ops Toolkit & Server

**Version:** `1.0.0`  
**Branch:** `engineering/security-hardening`  
**Package:** `dejavu_ops` (reusing `backend/app` core modules with zero duplicated business logic)

---

## Design Goal

Make DejaVu Ops usable both as a **standalone, credential-free Python toolkit + CLI** (`dejavu-ops`) and as the existing **FastAPI incident-intelligence server**, sharing one single source of truth for memory schemas, adaptive retrieval, durable feedback, evidence gating, and deterministic Kubernetes guardrails.

```mermaid
flowchart TD
    subgraph Consumers["Developer & Operator Entry Points"]
        SDK["Python SDK (dejavu_ops.DejaVuClient)"]
        CLI["CLI (dejavu-guardrail / tools/dejavu_guardrail.py)"]
        API["FastAPI Server (backend/app/main.py)"]
        UI["React Dashboard (frontend/src)"]
    end

    subgraph Toolkit["dejavu_ops Public Facade Layer"]
        CLIENT["dejavu_ops/client.py (DejaVuClient, LocalJsonMemoryStore)"]
        EXT["dejavu_ops/extensions.py (Protocols, ExtensionRegistry, Guards)"]
        GR["dejavu_ops/guardrails.py (GuardrailRegistry, 4 Rule Classes)"]
        CLIMOD["dejavu_ops/cli.py (Toolkit Subcommands)"]
    end

    subgraph Core["Shared Core (backend/app — zero duplication)"]
        MEM["models/incident_memory.py (IncidentMemoryRecord, RetrievalQuery)"]
        RET["services/adaptive_retrieval.py (AdaptiveRetriever, FeedbackLedger)"]
        AI["services/ai_provider.py (AIProvider, Offline/Gemini/OpenAI-compat)"]
        PREV["guardrails/prevention.py (propose_guardrail_from_memory)"]
        DBPOOL["guardrails/evaluator.py & rules.py (k8s-deployment-db-pool)"]
    end

    SDK --> CLIENT
    CLI --> CLIMOD --> CLIENT
    API --> MEM & RET & AI & PREV & DBPOOL
    UI --> API

    CLIENT --> EXT & GR
    CLIENT --> MEM & RET & PREV
    GR --> DBPOOL
    EXT --> MEM & RET & AI
```

---

## Layer Responsibilities

| Layer | Files | Responsibilities | External Deps Required? |
| --- | --- | --- | --- |
| **Public SDK facade** | [dejavu_ops/\_\_init\_\_.py](dejavu_ops/__init__.py), [client.py](dejavu_ops/client.py) | Typed entry point (`DejaVuClient`), credential-free atomic JSON store (`LocalJsonMemoryStore`), redacted export | No (offline) |
| **Extension boundary** | [dejavu_ops/extensions.py](dejavu_ops/extensions.py) | 6 `@runtime_checkable` `Protocol`s, explicit `reviewed=True` registration, scope-guarded retriever wrapper, redacting notifier wrapper | No (offline) |
| **Pluggable guardrails** | [dejavu_ops/guardrails.py](dejavu_ops/guardrails.py) | `GuardrailRegistry` wrapping existing `k8s-deployment-db-pool` unchanged + 3 declarative evaluators (`k8s-deployment-resources`, `config-threshold`, `custom-policy`) | No (`pyyaml` only) |
| **Unified CLI** | [dejavu_ops/cli.py](dejavu_ops/cli.py), [tools/dejavu_guardrail.py](tools/dejavu_guardrail.py) | Preserves `check`, `demo`, `notify`; adds `config-check`, `health`, `ingest`, `retrieve`, `feedback`, `export`, `eval`, `eval-rule` | No for offline commands |
| **Shared core domain** | `backend/app/models/incident_memory.py`, `backend/app/services/adaptive_retrieval.py`, `backend/app/services/ai_provider.py`, `backend/app/guardrails/*` | Single implementation of schemas, hard `(service, environment)` gating, IDF/signature ranking, bounded/reversible `FeedbackLedger`, evidence-backed draft proposal | No for offline mode |
| **Server runtime** | `backend/app/main.py`, `routes/*`, `services/runtime.py`, `security.py` | REST/WebSocket API, fail-closed token auth, Supabase/Hindsight/Slack/Gemini adapters | Yes (`[server]` / optional extras) |

---

## Packaging Architecture (`pyproject.toml`)

- **Core distribution (`dejavu-ops` 1.0.0)** ships only `dejavu_ops`, `app`, `app.guardrails`, `app.models`, and `app.services` via an explicit setuptools allowlist (`include-package-data = false`).
- **Mandatory runtime dependencies (4):** `pydantic>=2.10.0`, `pydantic-settings>=2.7.0`, `pyyaml>=6.0.2`, `httpx>=0.28.0`.
- **Optional extras:** `server`, `gemini`, `hindsight`, `slack`, `privacy`, `capture`, `test`, `dev`.
- **Non-packaged paths:** `frontend/`, `evals/`, `backend/tests/`, `.env*`, caches, logs, screenshots, and pitch media are excluded from wheels.
- **No duplicate retrieval or guardrail engine:** `DejaVuClient` delegates directly to `AdaptiveRetriever`, `FeedbackLedger`, `propose_guardrail_from_memory`, and `app.guardrails.evaluate`.

---

## Runtime Modes

1. **Standalone offline toolkit (default for `dejavu-ops`):**
   - Zero credentials, zero network calls, zero database server.
   - Durable single-host state under `--state-dir` (default `.dejavu/state/`) via `incident_memory.json` (atomic `mkstemp`/`fsync`/`os.replace`) and `feedback_ledger.json` (`RLock` + `fcntl.flock` + atomic replace).
2. **FastAPI server mode (`dejavu-ops[server]`):**
   - Uses the exact same `IncidentMemoryRecord`, `AdaptiveRetriever`, `FeedbackLedger`, and `prevention.py` modules behind Phase 0 fail-closed authentication (`API_ACCESS_TOKEN`, `ADMIN_API_TOKEN`, `EXPERIENCE_REVIEW_SECRET`, `NOTIFICATION_SECRET`).
3. **CI guardrail mode (`dejavu-guardrail`):**
   - Preserves trusted-base rule loading in [.github/workflows/guardrail.yml](.github/workflows/guardrail.yml), updated to also archive `dejavu_ops` from the base branch.

---

## Known Architectural Limits

- Local JSON state (`LocalJsonMemoryStore`, `FeedbackLedger`) targets single-host CLI/toolkit and dev workflows; multi-host HA deployments require Postgres/Supabase persistence under migration `010`.
- Standalone wheel `dejavu-guardrail` exposes the 8 toolkit subcommands; repo-only `check`/`demo`/`notify` run when `tools/dejavu_guardrail.py` is present (see [CLI_REFERENCE.md](CLI_REFERENCE.md)).
- `LocalJsonMemoryStore` uses atomic rename without cross-process `fcntl.flock` (unlike `FeedbackLedger`, which holds both `RLock` and `fcntl.flock`).
