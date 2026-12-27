# AI Provider Architecture — DejaVu Ops (Phase 2)

**Implementation:** [backend/app/services/ai_provider.py](backend/app/services/ai_provider.py)  
**SDK Migration:** Completely eliminated deprecated/EOL `google-generativeai` imports across the codebase; migrated to **`google-genai`** (`from google import genai`, lazy import) and updated `requirements/{base,test}.txt`.

---

## Provider Protocol & Implementations

| Provider | Trigger | Transport & Auth | Deadlines & Errors |
| --- | --- | --- | --- |
| `GeminiGenAIProvider` | `GEMINI_API_KEY` set (no proxy/Ollama) | `google.genai.Client(api_key=...)` inside `asyncio.to_thread` | `asyncio.wait_for(..., timeout=30s)`; maps timeout → `ProviderTimeoutError`, missing SDK/key → `ProviderUnavailableError`, cancellation propagates cleanly |
| `OpenAICompatibleProvider` | `LOBSTER_TRAP_BASE_URL` or `OLLAMA_BASE_URL` set | `httpx.AsyncClient` to `<base>/chat/completions` | Explicit `timeout_seconds` & connect timeout (`10s`); handles Lobster Trap policy denials via `ProviderPolicyDeniedError` |
| `OfflineDeterministicProvider` | Default when unconfigured | Zero network calls | Completions raise `ProviderUnavailableError` (callers use honest deterministic fallbacks); embeddings return labelled L2-normalized SHA-256 lexical hash vectors |

## Selection Precedence (`build_default_provider()`)

1. `LOBSTER_TRAP_BASE_URL` → `OpenAICompatibleProvider` (with `_lobstertrap` metadata)
2. `OLLAMA_BASE_URL` → `OpenAICompatibleProvider` (local Ollama, model `OLLAMA_MODEL`, default `llama3.1:8b`)
3. `GEMINI_API_KEY` → `GeminiGenAIProvider` (`GEMINI_MODEL`, `GEMINI_EMBEDDING_MODEL`)
4. Otherwise → `OfflineDeterministicProvider`

## Credential & Safety Boundaries

- All provider keys stay strictly server-side (`GEMINI_API_KEY` never enters `VITE_*` or frontend bundles).
- Optional Ollama support uses existing `httpx` — zero extra dependencies and zero automatic model downloads.
- When `google-genai` is not installed locally (e.g., offline test env), `GeminiGenAIProvider` raises `ProviderUnavailableError` cleanly and callers degrade honestly without crashing.
- No fake fallback commands (hardcoded MySQL `SHOW STATUS` removed in Phase 1).
