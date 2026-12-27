# Consumer Verification Report — Phase 4

**Date:** 2026-12-27  
**Branch:** `engineering/security-hardening`  
**Artifact:** `dejavu_ops-1.0.0-py3-none-any.whl` (built locally; **NOT** published to PyPI)

---

## 1. Wheel Build & Contents Inspection

Built from repository root after PEP 639 metadata update (`license = "MIT"`, `license-files = ["LICENSE"]`):

```bash
python3 -m pip wheel . --no-deps --no-build-isolation -w /tmp/dejavu_p4_verify
```

| Attribute | Verified Value |
| --- | --- |
| Filename | `dejavu_ops-1.0.0-py3-none-any.whl` |
| Size | `141,682` bytes |
| SHA-256 | `86765cda60e9fed0acc610a026589da55043bd35450d0c131566f047753c232c` |
| Total zip entries | `48` |
| Forbidden entries (`.env`, `node_modules`, `__pycache__`, `.pyc`, `evals/`, `dataset_`, `pitch`, `screenshot`, `test_`) | `[]` (**0**) |
| Build backend warnings | None |
| Temporary build dirs cleaned (`build/`, `*.egg-info`, `/tmp/dejavu_p4_verify`) | Yes |

*(No wheels or artifacts were published to PyPI or any external registry.)*

---

## 2. Isolated Clean Consumer Verification

Executed from `/tmp` with **Python 3.12 `-I`** (isolated mode — repo directory completely excluded from `sys.path`), importing `dejavu_ops` from the built wheel archive and storing state in a fresh temporary directory:

| # | Check | Result |
| --- | --- | --- |
| 1 | Public imports (`dejavu_ops`, `__version__ == "1.0.0"`, SDK symbols) from wheel outside repo | **PASS** |
| 2 | Offline incident ingestion & evidence-backed scoped retrieval | **PASS** |
| 3 | Durable feedback persistence across fresh `DejaVuClient(state_dir=...)` restart | **PASS** |
| 4 | `AuthorizationError` on un-authorized `revert_feedback()` & `ScopeIsolationError` on cross-env access | **PASS** |
| 5 | Pluggable guardrail evaluation (`FAIL` / `PASS`) | **PASS** |
| 6 | Credential-redacted JSON export (`export_json()`) | **PASS** |
| 7 | Standalone CLI invocations (`health`, `config-check` — boolean flags only, zero secret values) | **PASS** |

**Summary:** **7/7 clean consumer checks PASSED.**

---

## 3. Environment & Network Limitations (Honest Disclosure)

- **Offline dependency resolution:** This environment has no PyPI network access, so third-party runtime dependencies (`pydantic>=2.10.0`, `pydantic-settings>=2.7.0`, `pyyaml>=6.0.2`, `httpx>=0.28.0`) were supplied by the pre-existing Python 3.12 `backend/.venv/lib/python3.12/site-packages` during the isolated wheel test rather than downloaded fresh via `pip install dejavu_ops-*.whl` from PyPI.
- **Python minor-version ABI mismatch observed (expected):** An initial attempt mixing system `python3` (**3.14**) with compiled `pydantic_core` `.so` wheels from the Python **3.12** venv raised `ImportError: ArgsKwargs`. Re-running with matching Python **3.12** (`backend/.venv/bin/python -I`) passed all 7/7 checks. Consumers should always build/install inside a single matching virtual environment (`python3 -m venv .venv`).
- **Not tested in this offline run:**
  - `pip install ".[server]"`, `".[gemini]"`, `".[hindsight]"`, `".[slack]"`, `".[privacy]"`, `".[capture]"` from PyPI.
  - Installing on Python 3.11 or 3.13+ (tested on 3.12.16 only).
  - Publishing or installing from TestPyPI / PyPI (explicitly prohibited by task constraints).
- **Standalone vs. repo-checkout CLI:** In the standalone wheel, `dejavu-guardrail` exposes all 8 Phase 4 toolkit commands (`config-check`, `health`, `ingest`, `retrieve`, `feedback`, `export`, `eval`, `eval-rule`). Running `eval` still requires a repository checkout containing `evals/`, and repo-specific `check`/`demo`/`notify` run when `tools/dejavu_guardrail.py` is present.

---

## 4. Consumer Verification Command (Reproducible Online)

In an environment with PyPI access (or an internal wheelhouse):

```bash
python3 -m venv /tmp/dejavu-consumer && source /tmp/dejavu-consumer/bin/activate
pip install --upgrade pip build
python -m build --wheel -o /tmp/dejavu-dist .
pip install /tmp/dejavu-dist/dejavu_ops-1.0.0-py3-none-any.whl
cd /tmp && dejavu-guardrail health && dejavu-guardrail config-check
```
