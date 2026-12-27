# CLI Reference (`dejavu-guardrail` / `tools/dejavu_guardrail.py`)

Exit codes: `0` = PASS / OK · `1` = FAIL (policy violation / not found) · `2` = NEEDS_REVIEW / configuration error.  
**Secret guarantee:** The CLI never prints secret values.

## Original Guardrail Commands (Preserved Compatible)

| Command | Description |
| --- | --- |
| `check --rules DIR --rule ID [--version N] [--head DIR] [--base REF] [--path GLOB] [--json] [--github] [--summary-file FILE] [--result-file FILE]` | Evaluates declared Kubernetes manifests against a trusted adopted rule. |
| `demo [--rules DIR] [--rule ID]` | Runs bundled unsafe (`255 > 160` FAIL) and fixed (`153 <= 160` PASS) fixtures. |
| `notify --rules DIR --rule ID --app-url URL [--result-file FILE] [--github] [--allow-insecure-local]` | Posts check outcome to `/api/guardrails/notifications/ingest`. Reads `NOTIFICATION_SECRET` from env var (`--secret` deprecated). Requires `https://` except loopback with `--allow-insecure-local`. |

## Toolkit Commands (Phase 4)

| Command | Description | Output |
| --- | --- | --- |
| `config-check [--state-dir DIR]` | Reports boolean presence flags for known env vars (never prints values). | JSON |
| `health [--state-dir DIR]` | Checks SDK version, Python, PyYAML, writable state dir, and registered guardrail classes. | JSON |
| `ingest --file PATH [--state-dir DIR]` | Validates and registers an `IncidentMemoryRecord` JSON file. | JSON |
| `retrieve --service SVC --environment ENV --query TEXT [--signature SIG] [--tag TAG] [--top-k N] [--state-dir DIR]` | Runs strictly-scoped offline adaptive retrieval. | JSON |
| `feedback --incident-id ID --actor NAME --service SVC --environment ENV --vote {useful,irrelevant} [--outcome {succeeded,unverified,failed}] [--state-dir DIR]` | Records durable duplicate-safe feedback. | JSON |
| `feedback --revert FEEDBACK_ID [--local-admin] [--state-dir DIR]` | Reverts feedback (requires `ADMIN_API_TOKEN` env var or explicit `--local-admin`). | JSON |
| `export [--output PATH] [--state-dir DIR]` | Exports credential-redacted memory + feedback JSON. | JSON |
| `eval --checkout DIR [--suite {v1,v2}] [--output DIR]` | Runs the offline benchmark from an explicitly trusted source checkout using scratch copies. | Text + files |
| `eval-rule --rule-file JSON --target FILE` | Evaluates any pluggable rule class (`db-pool`, `resources`, `config-threshold`, `custom-policy`). | JSON (`0`/`1`/`2`) |
