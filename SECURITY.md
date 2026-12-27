# Security policy

DejaVu Ops is an experimental **single trusted workspace**. It is not a public or multi-tenant incident service. Do not provide real operational data to an experimental installation.

## Access and evidence

- Use separate operator, administrator, reviewer, and notification credentials. The current HTTP operator token represents **one workspace principal**, not a human user's identity. Do not share it across teams that require isolation or individual attribution.
- Structured memory scopes are operator-controlled via `OPERATOR_MEMORY_SCOPES` (JSON list of `service/environment` pairs; default `["local/local"]`). Callers cannot add scopes. Administrator intake overwrites prior review state; a distinct reviewer attests named existing evidence. Synthetic records remain synthetic when reviewed. Guardrail proposals are drafts and require separate adoption.
- Votes are attached to the authenticated workspace principal and an existing record in scope. An interactive vote does not assert a successful remediation. Older feedback files are not imported into the default HTTP feedback ledger.
- WebSocket subscriptions require authentication, allowed browser origin, and a known incident. Classic incident storage belongs to the single workspace. These checks are **not** tenant-level ACLs. Do not install the classic API over a database shared by mutually untrusted workspaces.
- Apply and verify migrations 010 and 011 in a disposable PostgreSQL/pgvector environment before any database deployment. Migration 011 replaces cross-incident event search with a scoped RPC requiring both service and environment.

## Configuration and state

- Bind the application to loopback. Run one backend process per `DEJAVU_STATE_DIR`; the lifespan lock rejects a concurrent owner. Compose mounts a durable named volume. Do not run shared state on untested network filesystems or delete the volume when retaining history.
- Keep provider URLs unset for offline work. A configured provider is an explicit operator trust decision. Proxy credentials are separate from Gemini keys. HTTP compatibility endpoints are restricted to loopback; Ollama is loopback-only. Pattern redaction is not a general data-loss-prevention guarantee.
- The experimental dependency sets do not install Pillow, pytesseract, or the native OCR engine. Image ingestion is disabled by default (`SCREEN_CAPTURE_ENABLED=false`); do not enable it or install the separate local OCR development requirements while CVE-2026-137940 remains unresolved. Text redaction does not require OCR.
- The wheel installs only the SDK and CLI. The full application uses a source checkout and separate service dependencies.

## Credential incident

The independent audit found copies in current inputs and reachable history. Current copies were sanitized where confirmed. This does **not** revoke credentials, clean historical commits, or clear visual/audio content. The owner must revoke or rotate the affected credentials, review available provider/database logs and prior distribution channels, and approve or reject release after a clean candidate scan. Do not paste secrets, reproduction payloads containing credentials, or environment dumps into reports or issues. Report concerns privately through a repository-owner-approved channel.

See [FINAL_INDEPENDENT_AUDIT.md](FINAL_INDEPENDENT_AUDIT.md) and [RELEASE_READINESS.md](RELEASE_READINESS.md).
