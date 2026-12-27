# Reproducibility Guide — DejaVu Ops

## Project Metadata & Dependency Separation

[pyproject.toml](pyproject.toml) defines:
- **Core runtime dependencies:** FastAPI, Uvicorn, Pydantic v2, Supabase, `google-genai`, `httpx`, `hindsight-client`, `pyyaml`, `pillow`, `pytesseract`, `slack-bolt`, `slack-sdk`, `numpy`, `websockets`.
- **Optional extras:**
  - `[privacy]` — `presidio-analyzer`, `presidio-anonymizer` (requires spaCy model download when used live)
  - `[capture]` — `mss`, `pynput` (local workstation screen-capture agent only)
  - `[test]` — `pytest`, `httpx`
  - `[dev]` — `pytest`, `ruff`, `mypy`, `pip-audit`
- **Offline lock snapshot:** [backend/requirements/lock-py312.txt](backend/requirements/lock-py312.txt) pins 82 packages from the verified local Python 3.12 test environment. Regenerate on a networked host with:
  ```bash
  uv pip compile pyproject.toml --output-file backend/requirements/lock-py312.txt
  ```
- **Frontend lockfile:** `frontend/package-lock.json` (use `npm ci --prefix frontend`).

## Offline Quickstart & Verification (Zero External Credentials)

```bash
# 1. Backend tests (356 tests, offline)
backend/.venv/bin/python -m pytest backend/tests -q

# 2. Guardrail CLI deterministic check & demo
python3 tools/dejavu_guardrail.py check --rules .dejavu/rules --rule checkout-db-pool-budget --head .
python3 tools/dejavu_guardrail.py demo --rules .dejavu/rules

# 3. Reproducible offline retrieval benchmarks
backend/.venv/bin/python evals/run_eval.py     # v1 (preserved byte-for-byte)
backend/.venv/bin/python evals/run_eval_v2.py  # v2 (52-query A/B/C/D ablation)

# 4. Frontend production build (code-split)
npm run build --prefix frontend

# 5. Validate Docker Compose configuration
docker compose -f docker/docker-compose.yml config
```

## Frontend Bundle Size Before vs. After Code Splitting

| Artifact | Before Split | After Split | Change |
| --- | ---: | ---: | ---: |
| Main entry `index-*.js` | `658.98 kB` (`204.47 kB` gzip) | **`106.57 kB` (`29.56 kB` gzip)** | **`-83.8%`** |
| Main CSS `index-*.css` | `129.02 kB` (`23.79 kB` gzip) | **`111.69 kB` (`21.21 kB` gzip)** | **`-13.4%`** |
| Lazy `RulesView-*.js` | *(bundled)* | `7.71 kB` (`2.70 kB` gzip) | Lazy on nav |
| Lazy `CausalGraph-*.js` | *(bundled)* | `13.28 kB` (`4.60 kB` gzip) | Lazy on tab |
| Lazy `Experiences-*.js` | *(bundled)* | `20.72 kB` (`5.75 kB` gzip) | Lazy on nav |
| `vendor-flow-*.js` (`reactflow`) | *(bundled)* | `282.46 kB` (`91.38 kB` gzip) | Lazy with graph |
| `vendor-motion-*.js` | *(bundled)* | `122.18 kB` (`40.27 kB` gzip) | Cached vendor |
| `vendor-ui-*.js` | *(bundled)* | `108.82 kB` (`34.24 kB` gzip) | Cached vendor |

## Dependency Audit Status (Honest Reporting)

| Tool | Status | Reason |
| --- | --- | --- |
| `pip-audit` | **UNVERIFIED** | Not installed in offline `.venv`; no PyPI/OSV network access in sandbox |
| `npm audit --prefix frontend` | **UNVERIFIED** | Offline sandbox (`getaddrinfo EAI_AGAIN registry.npmjs.org`) |

Run both on a networked CI runner (already wired in `.github/workflows/tests.yml`).
