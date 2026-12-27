# Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| HTTP `503` on API routes | Fail-closed auth secret unset | Set distinct random `API_ACCESS_TOKEN`, `ADMIN_API_TOKEN`, `EXPERIENCE_REVIEW_SECRET`, `NOTIFICATION_SECRET` in `backend/.env`. |
| HTTP `401` on `POST /api/events/text` or WS close `1008` | Missing/invalid `API_ACCESS_TOKEN` or disallowed `Origin` | Supply token via `Authorization: Bearer <token>` (or `OperatorAuthBar` in UI) and add frontend origin to `CORS_ORIGINS`. |
| HTTP `403` on `POST /api/guardrails/rules/adopt` or `revert` | Using `API_ACCESS_TOKEN` instead of `ADMIN_API_TOKEN` | Pass `X-Admin-Token: <ADMIN_API_TOKEN>`. Admin routes never accept the workspace token. |
| HTTP `422` on `POST /api/events/text` | Sending `content` via URL query params | Send JSON body `{"incident_id": "...", "content": "..."}`. |
| `dejavu-guardrail notify` exits `2` | Missing `NOTIFICATION_SECRET` env var or non-HTTPS URL | Export `NOTIFICATION_SECRET` (never pass `--secret`); use `https://` or loopback with `--allow-insecure-local`. |
| `FeedbackStorageError: Corrupted feedback ledger` | Invalid JSON or wrong `schema_version` | Inspect/restore the JSON file manually; DejaVu refuses to silently overwrite corrupted feedback history. |
| `ExtensionError: Refusing to register unreviewed extension` | `reviewed=True` omitted | Review extension code and register explicitly with `reviewed=True`. |
| `ProviderUnavailableError` / lexical fallback | `GEMINI_API_KEY` unset or `google-genai` not installed | Install `pip install -e ".[gemini]"` and set `GEMINI_API_KEY` server-side, or run in offline deterministic mode. |
| Playwright E2E fails with missing browser | Chromium binary not downloaded | Run `(cd frontend && npx playwright install chromium)` on a networked host. |
