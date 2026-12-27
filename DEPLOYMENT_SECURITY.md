# Deployment Security — DejaVu Ops (Phase 3)

## Container Hardening Summary

| Control | Backend (`backend/Dockerfile`) | Frontend (`frontend/Dockerfile`) | Compose (`docker/docker-compose.yml`) |
| --- | --- | --- | --- |
| Non-root user | `USER 10001:10001` (`appuser`) | `USER 101:101` (`nginx-unprivileged`) | Enforced |
| Build context | Repo root (`..`), explicit copies (`app`, `tools`, `.dejavu`, `deploy`, `demo`) | `../frontend`, `npm ci --no-audit --no-fund` | Explicit |
| `.dockerignore` | Root `.dockerignore` blocks `.env`, `.venv`, `node_modules`, `__pycache__`, pitch media, state | `frontend/.dockerignore` blocks `.env`, `dist`, `node_modules`, reports | Enforced |
| Read-only root FS | Compatible (`HOME=/tmp`, state under `/tmp/dejavu-state`) | Compatible (`/tmp`, `/var/cache/nginx`, `/var/run` tmpfs) | `read_only: true` |
| Capabilities / escalation | No setuid needed | Unprivileged port `8080` | `cap_drop: [ALL]`, `no-new-privileges:true` |
| Resource limits | — | — | Backend `1g` / `1.0 CPU`; Frontend `256m` / `0.5 CPU` |
| Ports | `8000` internal | `8080` internal | Loopback-only (`127.0.0.1:8000`, `127.0.0.1:3000`) |
| Health check | Python `/health` probe | `wget` `/` probe | `condition: service_healthy` |
| Graceful shutdown | Exec-form `uvicorn --timeout-graceful-shutdown 15` | nginx default | `stop_grace_period: 15s` |
| Privileged / docker.sock | Never | Never | Never |
| Base image digest pinning | **UNVERIFIED (offline)** — pin `@sha256:<digest>` during networked release build | **UNVERIFIED (offline)** — pin `@sha256:<digest>` during networked release build | — |

## Nginx Web Security (`frontend/nginx.conf`)

- `server_tokens off;`
- `client_max_body_size 10m;`, explicit body/connect/read/send timeouts
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`
- `Content-Security-Policy`: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'self'; form-action 'self';`
- `/api/`: `Cache-Control: no-store, no-cache, must-revalidate, private` + `Pragma: no-cache`
- `/ws/`: HTTP/1.1 upgrade headers preserved with `proxy_read_timeout 120s;`

## Remaining Operational Checks

- Pin base image `@sha256` digests in a networked release pipeline (do **not** fabricate digests offline).
- Terminate TLS at your ingress/load balancer and keep `HTTPS`/`WSS` mandatory.
- For multi-replica backend deployments, back `FeedbackLedger` and WebSocket pub/sub with Supabase/Redis rather than local tmpfs.
