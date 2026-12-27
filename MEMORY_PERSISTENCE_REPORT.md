# Memory Persistence Report — Phase 3

**Implementation:** `FeedbackLedger` in [backend/app/services/adaptive_retrieval.py](backend/app/services/adaptive_retrieval.py) · wired in [backend/app/routes/intelligence.py](backend/app/routes/intelligence.py)

## Architecture

- **Credential-free durable mode:** Stores versioned JSON (`schema_version: 1`) locally via `DEJAVU_FEEDBACK_LEDGER_PATH` and `DEJAVU_MEMORY_STORE_PATH` (default directory `.dejavu/state/`, excluded by `.gitignore`). Zero extra database infrastructure required.
- **Atomic writes:** Writes to sibling temp file (`tempfile.mkstemp`), calls `flush()` + `os.fsync()`, then atomically swaps via `os.replace()`.
- **Concurrency safety:** Uses `threading.RLock()` (in-process) plus `fcntl.flock(LOCK_EX)` advisory file lock (cross-process on POSIX) and reloads before mutating so concurrent writers never clobber updates.
- **Fail-loud corruption handling:** Invalid JSON or mismatched `schema_version` raises `FeedbackStorageError` without overwriting the corrupted file.
- **Rollback on write failure:** If persistence fails (`OSError` / disk full), in-memory mutation (including `superseded_by` and `reverted`) is rolled back and the route returns HTTP `503`. Feedback is **never silently discarded**.

## Verified Guarantees (`test_phase3_reliability.py` + Clean-Dir E2E)

| Property | Test | Result |
| --- | --- | --- |
| Persistence across restart | Write → reset globals → reload → retrieve | **PASS** (`feedback_vote_count=1`, `delta=+0.20`) |
| Duplicate protection across restart | Same actor/vote after reload | **PASS** (`duplicate=True`) |
| Scope isolation | `prod` vote queried under `staging` | **PASS** (`(0.0, 0)`) |
| Revert persistence across restart | `revert()` → reload | **PASS** (`(0.0, 0)`) |
| Concurrent multi-threaded writes | 12 concurrent threads | **PASS** (`count=12`, bounded at `+0.25`) |
| Corrupted file protection | Malformed JSON / wrong schema | **PASS** (raises `FeedbackStorageError`, file untouched) |
| Write-failure rollback | Forced write error | **PASS** (in-memory state rolled back) |

## Limitations

- `fcntl.flock` is POSIX/single-host only. Multi-host Kubernetes deployments should back `FeedbackLedger` with Supabase Postgres tables (migration `009`/`010`).
- Local JSON files do not provide automatic backups or PITR.
