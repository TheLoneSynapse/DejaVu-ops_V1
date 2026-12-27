# Contributing to DejaVu Ops

Thank you for contributing!

## Principles
1. **Security first:** Never commit `.env` files, credentials, real customer logs, or `node_modules/`.
2. **Deterministic guardrails stay deterministic:** Do not put LLM calls inside `PASS`/`FAIL` evaluators.
3. **Advisory vs. blocking separation:** Incident memory and AI output remain advisory until reviewed and merged as versioned rules.
4. **Honest evaluation:** Keep `evals/dataset_dev.json`, `evals/dataset_heldout.json`, and `evals/results/eval_results.*` historical artifacts unchanged; create new versioned splits for changes.

## Local Workflow
```bash
python -m pip install -e ".[dev,test]"
python -m pytest backend/tests -q
python evals/run_eval_v2.py
npm ci --prefix frontend && npm run build --prefix frontend
git diff --check
```

## Pull Request Checklist
- [ ] All tests pass offline without external credentials or paid APIs
- [ ] New security/bug fixes include a failing-before / passing-after regression test
- [ ] No secrets or backend env vars added to `frontend/` or `VITE_*`
- [ ] Extension or schema changes documented in `SDK_REFERENCE.md` / `API_CONTRACTS.md`
- [ ] Commit messages describe the engineering change clearly
