# Example 7: CI Integration Snippet (GitHub Actions)

Add this job to enforce a reviewed rule file from the **base branch** without exposing secrets to pull requests:

```yaml
name: dejavu-guardrail
on:
  pull_request:
    paths: ["deploy/**/*.yaml"]

permissions:
  contents: read

jobs:
  capacity-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python -m pip install pyyaml
      - run: |
          mkdir -p .guardrail-base
          git archive "origin/${{ github.base_ref }}" .dejavu tools backend/app dejavu_ops | tar -x -C .guardrail-base
      - run: |
          python .guardrail-base/tools/dejavu_guardrail.py check \
            --rules .guardrail-base/.dejavu/rules \
            --rule checkout-db-pool-budget \
            --base "origin/${{ github.base_ref }}" \
            --head .
```

To enable authenticated failure notifications, set `APP_URL` (repository variable) and `NOTIFICATION_SECRET` (repository secret) — never pass the secret via CLI flags (`notify` reads `NOTIFICATION_SECRET` from the environment).
