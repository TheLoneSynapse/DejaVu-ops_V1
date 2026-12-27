# DejaVu Ops

**Evidence-backed incident memory and deterministic pre-merge Kubernetes guardrails.**

[![Status: Experimental](https://img.shields.io/badge/status-experimental%20alpha-amber)](#release-status--honest-limitations)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab)](#installation)
[![Offline Toolkit](https://img.shields.io/badge/offline%20mode-credential--free-10b981)](#5-minute-offline-quick-start)

> **Security notice (before public deployment):** Early Git history contained real credentials (removed from the working tree on `engineering/security-hardening`). Owner-gated key rotation, `git filter-repo` history cleanup, and Supabase migration `010` are still pending before any live deployment. See [CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md), [GIT_HISTORY_CLEANUP_GUIDE.md](GIT_HISTORY_CLEANUP_GUIDE.md), and [SECURITY.md](SECURITY.md).

---

## The Problem

Engineering teams repeat the same production incidents because postmortems sit in wikis, Slack threads, and tribal memory. When an engineer prepares a risky Kubernetes rollout or investigates an outage, relevant past evidence is hard to find—and unverified AI guesses risk leaking cross-environment data or giving bad advice with fake confidence numbers.

## What DejaVu Ops Does

DejaVu Ops is a **standalone, credential-free Python toolkit + CLI (`dejavu-ops`)** and an **optional FastAPI + React incident workspace**. It separates two things that are often dangerously blurred:

1. **Advisory incident memory:** Strictly scoped `(service, environment)` incident retrieval with explicit provenance, verified facts separated from model hypotheses, bounded and reversible human feedback, and abstention when evidence is weak.
2. **Deterministic deployment guardrails:** Schema-validated, human-reviewed rules (`k8s-deployment-db-pool`, `k8s-deployment-resources`, `config-threshold`, `custom-policy`) that evaluate YAML/JSON manifests before merge and always emit `auto_deploy: false`.

It does **not** perform model training, autonomous incident remediation, or automatic infrastructure modification.

---

## Architecture

```mermaid
flowchart LR
    subgraph Entry["Entry Points"]
        SDK["Python SDK<br/>dejavu_ops.DejaVuClient"]
        CLI["CLI<br/>dejavu-guardrail"]
        API["FastAPI Server<br/>(source checkout)"]
        UI["React Dashboard<br/>(dark zinc UI)"]
    end

    subgraph Toolkit["dejavu_ops Facade"]
        EXT["ExtensionRegistry<br/>(reviewed=True, scope & redaction guards)"]
        GR["GuardrailRegistry<br/>(4 rule classes, draft → NEEDS_REVIEW)"]
        MEMSTORE["LocalJsonMemoryStore<br/>(atomic + fcntl.flock)"]
    end

    subgraph Core["Shared Core (backend/app)"]
        SCHEMA["IncidentMemoryRecord<br/>(facts vs hypotheses)"]
        RET["AdaptiveRetriever + FeedbackLedger<br/>(strict scope, bounded, reversible)"]
        PREV["prevention.py<br/>(evidence gate → draft rule)"]
        DBPOOL["guardrails/evaluator.py<br/>(rollout surge DB pool math)"]
    end

    SDK & CLI --> Toolkit
    API --> Core
    UI --> API
    Toolkit --> Core
    EXT -. wraps .-> RET
    GR -. wraps .-> DBPOOL
```

See [FRAMEWORK_ARCHITECTURE.md](FRAMEWORK_ARCHITECTURE.md) and [ARCHITECTURE.md](ARCHITECTURE.md) for full runtime boundaries.

---

## Incident Intelligence Workflow

```text
1. Ingest     Validate incident record (service, environment, symptoms, evidence)
2. Isolate    Enforce hard (service, environment) boundary before ranking
3. Retrieve   Combine IDF keywords, error signatures, outcomes, recency, feedback
4. Abstain    Return empty result rather than guessing when evidence is insufficient
5. Advise     Separate verified root cause from model hypotheses; human approval required
6. Prevent    Draft guardrail rule only from verified evidence → review → CI check
7. Feedback   Record Useful/Irrelevant votes with duplicate caps & admin-only reversal
```

---

## Verified Capabilities

| Area | Status | Notes |
| --- | --- | --- |
| Offline Python SDK (`dejavu_ops` 1.0.0a1) | SDK-only wheel | File-backed evidence, advisory retrieval, feedback, and guardrail evaluation |
| CLI (`dejavu-guardrail`) | Installed SDK plus repository tools | The installed `eval` command needs a trusted checkout; `check`, `demo`, and `notify` are repository tools |
| Local React + FastAPI | Single trusted workspace | Offline creation/listing and structured evidence; Supabase-backed timeline integrations are optional |
| Benchmarks | Synthetic fixtures | Scoped retrieval and abstention; feedback produced **no aggregate improvement** in v2 |
| External services / production | Unverified; not supported for public deployment | See [Security](SECURITY.md) and [release readiness](RELEASE_READINESS.md) |

---

## Installation

**SDK only (POSIX, Python 3.11+):**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install .
dejavu-guardrail health
```

This package does not install FastAPI, the dashboard, database migrations, or the demo. There is no `[server]` extra. For wheel evaluation from another directory, run `dejavu-guardrail eval --suite v2 --checkout /path/to/trusted/DejaVu-ops --output ./evaluation`. It copies the selected benchmark to scratch storage before executing it.

**Full local application (from the repository root, Node.js 22.12+):**

```bash
pip install -r backend/requirements/base.txt
npm ci --prefix frontend
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --workers 1
# In a second terminal:
npm run dev --prefix frontend -- --host 127.0.0.1
```

Start with fresh isolated state and distinct synthetic `API_ACCESS_TOKEN`, `ADMIN_API_TOKEN`, and `EXPERIENCE_REVIEW_SECRET` environment values. Leave Supabase and external provider settings empty. Use `http://localhost:3000`; apply the operator token in the UI. Create an incident, then submit and verify its structured evidence using the respective role credentials. The default scope is `local/local`; reviewed synthetic evidence remains synthetic. Offline timeline ingestion, reports, and live provider predictions are not promised. Screen capture/OCR is excluded from the default experimental install; do not install the local OCR development requirements until its dependency advisory is resolved. See [Security](SECURITY.md) for the scope and storage model.

---

## 5-Minute Offline Quick Start

Once dependencies are installed, the SDK quick start needs no provider keys, Supabase project, or network.

### 1. Run the deterministic deployment guardrail CLI

```bash
python3 tools/dejavu_guardrail.py check --rules .dejavu/rules \
  --rule checkout-db-pool-budget --head .
# Checked-in deployment: 17 x 9 = 153 <= 160 (exit 0)

python3 tools/dejavu_guardrail.py demo --rules .dejavu/rules
# Demonstrates unsafe 17 x 15 = 255 > 160 and corrected 17 x 9 = 153 <= 160
```

### 2. Check toolkit health & config presence (never prints secrets)

```bash
dejavu-guardrail health
dejavu-guardrail config-check
```

### 3. Use the Python SDK offline

```python
from dejavu_ops import DejaVuClient

client = DejaVuClient(state_dir=".dejavu/state")
client.register_incident({
    "incident_id": "inc-demo-01",
    "title": "Checkout DB pool exhaustion during surge rollout",
    "service": "checkout-api",
    "environment": "prod",
    "symptoms": ["HTTP 504", "connection pool exhausted"],
    "error_signatures": ["http_504", "connection_pool_exhausted"],
    "technology_tags": ["postgresql", "kubernetes"],
    "verified_root_cause": "17 pods x DB_POOL_SIZE=15 exceeded 160 connections",
    "remediation_actions": [
        {"action": "Lower DB_POOL_SIZE to 9", "status": "succeeded", "verified": True}
    ],
    "evidence_references": [
        {"ref_id": "ev-01", "kind": "yaml", "summary": "255 > 160", "verified": True}
    ],
    "verification_status": "synthetic",
    "provenance": {"source_system": "quickstart", "is_synthetic": True},
})

result = client.retrieve({
    "service": "checkout-api",
    "environment": "prod",
    "query_text": "HTTP 504 connection pool exhausted",
    "error_signatures": ["http_504"],
})
print(client.export_json(result))
```

Explore all 7 runnable examples in [examples/](examples/) (`01_offline_memory.py` through `07_ci_integration.md`).

### 4. Optional: start the API & React dashboard locally

```bash
# Terminal 1 (from repo root, with API_ACCESS_TOKEN set for auth)
cd backend && python -m uvicorn app.main:app --reload --port 8000

# Terminal 2 (from repo root)
npm ci --prefix frontend && npm run dev --prefix frontend
```

Open `http://localhost:3000` and click **Sign in** in the top bar to paste your in-memory `API_ACCESS_TOKEN` (never stored in `localStorage` or bundled into JS).

---

## Offline Benchmark Results (Synthetic Data)

> **Important:** All benchmark metrics below come from **versioned synthetic offline datasets**, not live customer incidents. They verify scoping, ranking, abstention, and feedback mechanics—they do **not** establish real-world incident accuracy.

### Held-Out v2 Ablation (`evals/dataset_heldout_v2.json` — 22 records, 52 queries)

| Mode | P@1 | P@3 | R@3 | MRR | Cross-Env Leaks | Cross-Svc Leaks | Abstention Acc. | Avg Latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `A_unscoped_keyword` | 0.750 | 0.385 | 0.779 | 0.779 | **23** | **55** | 0.333 (5/15) | 0.167 ms |
| `B_scoped_keyword` | 0.923 | 0.881 | 0.933 | 0.933 | **0** | **0** | 0.933 (14/15) | 0.029 ms |
| `C_scoped_adaptive_no_fb` | **0.981** | **0.897** | **1.000** | **0.990** | **0** | **0** | **1.000 (15/15)** | 0.307 ms |
| `D_scoped_adaptive_with_fb`\* | **0.981** | **0.897** | **1.000** | **0.990** | **0** | **0** | **1.000 (15/15)** | 0.296 ms |

\*Includes adversarial 5× vote-stuffing test; bounded duplicate-safe caps prevented ranking degradation.

- **Known failure (`q06`, `similar_symptom_diff_cause`):** Ranked `v2-chk-pool-new` ahead of `v2-chk-seqscan` (`R@3=1.0`, `MRR=0.5`, `P@1=0.0`) because symptom tokens overlapped heavily without semantic/SQL plan evidence.
- **v1 baseline comparison (`evals/results/eval_results.json`, 8 dev / 10 held-out queries):** Held-out `P@3` improved from `0.450` (unscoped keyword) to `0.950` (scoped adaptive), cross-env leaks dropped `5 → 0`, and controlled feedback rank-shift + revert restored the exact original order. Both v1 artifacts are preserved byte-for-byte.

Reproduce offline:

```bash
python3 evals/run_eval.py
python3 evals/run_eval_v2.py
```

---

## Demo media

Screenshots and pitch binaries are not part of the experimental publication candidate. Run the synthetic offline scenario locally instead.

## Security Boundaries

| Boundary | Actual Behavior |
| --- | --- |
| API & WebSocket auth | Fail-closed bearer / `X-Admin-Token` / `X-Experience-Review-Key` / `X-Notification-Secret`; only `GET /health` is public |
| Extension loading | Explicit in-process Python objects with `reviewed=True` and regex name validation — zero auto-discovery or remote plugins |
| Scope isolation | `_ScopeGuardedRetriever` pre-filters corpus and post-filters outputs on `(service, environment)` |
| Guardrail safety | Draft/unreviewed rules always return `NEEDS_REVIEW`; all evaluators return `auto_deploy: false`; YAML uses safe `_StrictLoader` |
| Redaction & egress | `_redact_mapping()` scrubs common credential patterns in `export_json()` and custom notifiers; local screen capture posts OCR text only |
| Not guaranteed | Pattern-based redaction can miss custom secrets/PII; Slack/manual text is not universally sanitized pre-ingestion; approved `reviewed=True` Python extensions run with host process privileges |

---

## Release Status & Known Limitations

- **Recommended designation:** **`v1.0.0-alpha.1` (experimental open-source toolkit / prototype workspace)** — Python candidate metadata is `1.0.0a1`. Publication is blocked; see [RELEASE_READINESS.md](RELEASE_READINESS.md).
- **Owner gates:** Rotate previously exposed credentials and approve the publication scope and history procedure. Experimental local use does not require deploying any database migration.
- **Offline-unverified checks:** Fresh PyPI install (`pip install dejavu-ops`), `pip-audit`/`npm audit`, `ruff`/`mypy`/`gitleaks`, hosted GitHub Actions CI run, Docker image build & `@sha256` digest pinning, live Gemini/Hindsight/Slack/Supabase integrations, and live Playwright/Chromium browser E2E.
- **Scale & storage:** `LocalJsonMemoryStore` and `FeedbackLedger` use single-host JSON files with `RLock` + `fcntl.flock`; multi-node deployments require Postgres/Supabase.

---

## Documentation Index

| Category | Guides |
| --- | --- |
| **Getting started** | [QUICKSTART.md](QUICKSTART.md) · [SDK_REFERENCE.md](SDK_REFERENCE.md) · [CLI_REFERENCE.md](CLI_REFERENCE.md) · [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| **Extending & contributing** | [EXTENSION_DEVELOPMENT.md](EXTENSION_DEVELOPMENT.md) · [EXTENSION_SECURITY.md](EXTENSION_SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [examples/](examples/) |
| **Architecture & API** | [FRAMEWORK_ARCHITECTURE.md](FRAMEWORK_ARCHITECTURE.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [API_CONTRACTS.md](API_CONTRACTS.md) · [INCIDENT_MEMORY_ARCHITECTURE.md](INCIDENT_MEMORY_ARCHITECTURE.md) |
| **Evaluation & AI** | [RETRIEVAL_METHODOLOGY.md](RETRIEVAL_METHODOLOGY.md) · [RETRIEVAL_BENCHMARK_REPORT.md](RETRIEVAL_BENCHMARK_REPORT.md) · [RETRIEVAL_EVALUATION_V2.md](RETRIEVAL_EVALUATION_V2.md) · [FEEDBACK_AND_RANKING.md](FEEDBACK_AND_RANKING.md) · [AI_PROVIDER_ARCHITECTURE.md](AI_PROVIDER_ARCHITECTURE.md) |
| **Security & ops** | [SECURITY.md](SECURITY.md) · [CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md) · [GIT_HISTORY_CLEANUP_GUIDE.md](GIT_HISTORY_CLEANUP_GUIDE.md) · [DEPLOYMENT_SECURITY.md](DEPLOYMENT_SECURITY.md) · [REPRODUCIBILITY.md](REPRODUCIBILITY.md) |
| **History & release** | [CHANGELOG.md](CHANGELOG.md) · [RELEASE_READINESS.md](RELEASE_READINESS.md) · [ENGINEERING_ROADMAP.md](ENGINEERING_ROADMAP.md) · [CONSUMER_VERIFICATION.md](CONSUMER_VERIFICATION.md) |

---

## License & Attribution

Originally created by **APEX SYNAPSE** for HackWithHyderabad 4.0 and subsequently hardened across Phases 0–5. Licensed under the [MIT License](LICENSE).
