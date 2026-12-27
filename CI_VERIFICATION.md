# CI Verification & Workflow Security — Phase 3

**Workflows:** [.github/workflows/tests.yml](.github/workflows/tests.yml) · [.github/workflows/guardrail.yml](.github/workflows/guardrail.yml)

## Least-Privilege Design

- Top-level `permissions: contents: read` on both workflows.
- No repository secrets passed to untrusted `pull_request` jobs in `tests.yml`.
- `guardrail.yml` checks out the **trusted base branch's** checker and rules via `git archive` so PRs cannot weaken the rules checking them, and now passes `NOTIFICATION_SECRET` via environment variable (not `--secret` CLI flag).

## Local vs. Hosted CI Execution Status

| Check | Workflow Job | Local Verification | Hosted GitHub Actions |
| --- | --- | --- | --- |
| Backend unit + security + Phase 1–3 tests | `backend` | **PASS (`356 passed`, exit 0)** | **UNVERIFIED** (not pushed) |
| Offline eval v2 (`run_eval_v2.py`) | `backend` | **PASS** (52 queries, 0 leaks) | **UNVERIFIED** (not pushed) |
| Forbidden tracked files guard | `security-checks` | **PASS** (`0` forbidden files) | **UNVERIFIED** (not pushed) |
| Frontend production build | `frontend` | **PASS** (`106.57 kB` entry) | **UNVERIFIED** (not pushed) |
| Redacted secret scan | `security-checks` | **PASS** (custom Python scan: `0` hits; `gitleaks` binary not installed locally) | **UNVERIFIED** (not pushed) |
| `ruff` / `mypy` | `backend` | **UNVERIFIED** (not installed in offline `.venv`) | Configured (`continue-on-error: true` until baseline clean) |
| `pip-audit` / `npm audit` | `backend` / `frontend` | **UNVERIFIED** (offline sandbox) | Configured (`continue-on-error: true`) |
| Playwright browser E2E | `frontend` | **UNVERIFIED** (Chromium binary missing locally) | Configured |
| Docker Compose config syntax | — | **PASS** (`docker compose config`) | Recommend adding image build job on release branch |

*Note: Pin third-party GitHub Actions (e.g., `actions/checkout`, `gitleaks`) by full commit SHA when preparing production CI.*
