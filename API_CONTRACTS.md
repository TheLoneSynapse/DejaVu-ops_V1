# API Contracts — DejaVu Ops (Phase 1)

**Authentication baseline:** Every endpoint except `GET /health` is **fail-closed** (`HTTP 503` if its required server secret is unset; `401`/`403` on missing/invalid credentials). Zero secrets are accepted in URL query parameters.

---

## Authorization Headers

| Scheme | Header | Env Var | Scope |
| --- | --- | --- | --- |
| Workspace API | `Authorization: Bearer <token>` or `X-API-Key: <token>` | `API_ACCESS_TOKEN` | Incidents, events, post-mortems, predictions, experiences (non-delete/non-review), guardrail read/draft/evaluate, Hindsight status/recall/reflect, WebSocket |
| Admin | `X-Admin-Token: <token>` or `Authorization: Bearer <token>` | `ADMIN_API_TOKEN` | `POST /api/guardrails/rules/adopt`, notification preferences save/test, `DELETE /api/incidents/{id}`, `DELETE /api/experiences/{id}`, `POST /api/hindsight/retain` |
| Lesson Review | `X-Experience-Review-Key: <token>` | `EXPERIENCE_REVIEW_SECRET` | `PUT /api/experiences/{id}/review` |
| CI Notification Ingest | `X-Notification-Secret: <token>` | `NOTIFICATION_SECRET` | `POST /api/guardrails/notifications/ingest` |
| Demo Guard | `ENABLE_DEMO_ROUTES=true` + Workspace API token | `ENABLE_DEMO_ROUTES` | `POST /api/demo/*` (`403` when `false`, the default) |
| WebSocket | `Sec-WebSocket-Protocol: bearer.<token>` (browser), `Authorization: Bearer`, or `X-API-Key` + allowed `Origin` | `API_ACCESS_TOKEN` + `CORS_ORIGINS` | `WS /ws/{client_id}` (rejects with close code `1008` unauthorized/bad origin, `1011` unconfigured) |

*Note: `ADMIN_API_TOKEN` **never** accepts `API_ACCESS_TOKEN`. `X-Admin-Token` takes precedence over `Authorization` when a caller presents both.*

---

## Key Endpoint Contracts (Phase 1 Changes Highlighted)

### `POST /api/events/text` *(Updated — JSON Body Required)*
- **Auth:** `API_ACCESS_TOKEN`
- **Request Body (`TextEventRequest`):**
  ```json
  {
    "incident_id": "uuid",
    "content": "string (1..50000 chars)",
    "source": "slack | screen | agent",
    "actor": "string | null (max 120)"
  }
  ```
- **Breaking safety change:** Query-parameter-only submissions are **rejected (`422`)** so sensitive incident content is never logged in URLs/proxies.
- **Response (`200 TextEventResponse`):**
  ```json
  {
    "events": [],
    "warnings": [],
    "co_responder": null,
    "experience_warnings": [],
    "hindsight_memories": [],
    "prediction": null,
    "error": null
  }
  ```
- **Errors:** `401` invalid/missing token · `422` validation error · `503` unconfigured auth.

### `POST /api/events/image`
- **Auth:** `API_ACCESS_TOKEN`
- **Request:** `multipart/form-data` (`incident_id`, `image`, optional `source`, `actor`, `redacted_text`).
- **Constraints:** Max **10 MiB** (`413`), magic-byte check for PNG/JPEG/WEBP/GIF (`415`), OCR + fail-closed redaction (`422`).

### `POST /api/predictions/generate/{incident_id}` *(Fixed)*
- **Auth:** `API_ACCESS_TOKEN`
- **Response (`200`):** Saved `Prediction` object when `confidence >= 0.55`, or `{"message": "...", ...}` when insufficient data / low confidence. *(Previously crashed with `AttributeError: 'NoneType' object has no attribute 'model_dump'`.)*
- **Errors:** `401` · `500` generic `"Failed to generate prediction."` (no raw trace) · `503`.

### `POST /api/postmortems/generate/{incident_id}` *(Fixed)*
- **Auth:** `API_ACCESS_TOKEN`
- **Behavior:** Collects prior-incident warnings **excluding** the current incident and passes aligned keys (`action`, `similarity`) to `GeminiService`.
- **Errors:** `400` incident not found · `401` · `500` generic `"Failed to generate post-mortem."` · `503`.

### `GET /api/postmortems/incident/{incident_id}/markdown` *(Fixed)*
- Guards against missing incident (`404` instead of `AttributeError`).

### `POST /api/guardrails/rules/draft` & `/drafts`
- **Auth:** `API_ACCESS_TOKEN`
- **Validation:** `DraftRequest.rule_id` must match `^[a-z0-9][a-z0-9-]{0,63}$` (`422` otherwise).

### `POST /api/guardrails/rules/adopt`
- **Auth:** `ADMIN_API_TOKEN`
- **Validation:** Strict `rule_id` allowlist, positive non-bool `version`, symlink & directory-escape rejection (`422`), existing version conflict (`409`).

### `POST /api/hindsight/retain`
- **Auth:** `ADMIN_API_TOKEN`
- **Behavior:** Applies credential regex redaction before calling Hindsight.
- **Response honesty fields:**
  - Cloud success: `{"retained": true, "persisted": true, "cached": false, "mode": "hindsight", "bank_id": "..."}`
  - Unconfigured local demo: `{"retained": true, "persisted": false, "cached": true, "mode": "local-fallback", "bank_id": "..."}`
  - Remote failure: `{"retained": false, "persisted": false, "cached": true, "mode": "unavailable", "bank_id": "...", "error": "..."}`

### `POST /api/hindsight/recall` & `/reflect`
- **Auth:** `API_ACCESS_TOKEN`
- **Behavior:** Passes `tags_match="all_strict"` when `service`/`environment` are provided; local fallback enforces exact all-tag match.

### `POST /api/guardrails/notifications/ingest`
- **Auth:** `X-Notification-Secret` (`NOTIFICATION_SECRET`)
- **Behavior:** Idempotent by event hash; returns `{"accepted": true, "status": ..., "delivery_id": ..., "event_id": ..., "message_ts": ...}`.

### `POST /api/guardrails/notifications/preferences` & `/test`
- **Auth:** `ADMIN_API_TOKEN` (and `NOTIFICATION_SECRET` / `SLACK_BOT_TOKEN` presence checks → `503`).

### `POST /api/demo/*`
- **Auth:** `API_ACCESS_TOKEN` **AND** `ENABLE_DEMO_ROUTES=true` (`403` by default).
- **Synthetic labeling:** `/replay` returns `is_synthetic: true` and prefixes demo forecast text with `[SYNTHETIC DEMO]`.

### `GET /health` *(Public)*
- Returns liveness and boolean integration presence flags only — no secrets, no credential validation.

---

## Standard Error Status Codes

| Status | Meaning |
| --- | --- |
| `400` | Invalid request state (e.g., missing incident on post-mortem generate) |
| `401` | Missing/invalid workspace API token or notification secret |
| `403` | Valid API token lacking admin privilege, invalid review/admin secret, or disabled demo route |
| `404` | Resource not found |
| `409` | Conflict (e.g., rule version file already exists) |
| `413` | Image upload exceeds 10 MiB limit |
| `415` | Unsupported/invalid image format (failed magic-byte check) |
| `422` | Schema/input validation failure (including invalid `rule_id` or query-param-only `/api/events/text`) |
| `500` | Sanitized internal error (full trace logged server-side only) |
| `503` | Required auth secret unconfigured (fail-closed) or configured Supabase storage unavailable |
