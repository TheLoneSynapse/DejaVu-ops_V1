"""Minimal AI provider abstraction using `google-genai` (replacing EOL `google-generativeai`).

Supports:
- `GeminiGenAIProvider`: server-side `google.genai` SDK with deadlines & cancellation
- `OpenAICompatibleProvider`: Lobster Trap proxy or optional local Ollama (`http://127.0.0.1:11434/v1`)
- `OfflineDeterministicProvider`: zero-network lexical hashing embeddings & explicit offline status

Never invokes external inference unless explicitly configured with credentials/URL.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol

import httpx

from .redaction import redact_model_input

from ..config import settings

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
MODE_GEMINI_GENAI = "google-genai"
MODE_OPENAI_COMPAT = "openai-compatible"
MODE_OFFLINE_LEXICAL = "lexical-fallback (not semantic: verify retrieval manually)"


class ProviderError(RuntimeError):
    """Base error raised when an AI provider fails or is unavailable."""


class ProviderUnavailableError(ProviderError):
    """Provider SDK missing, unconfigured, or unreachable."""


class ProviderTimeoutError(ProviderError):
    """Provider request exceeded its deadline."""


class ProviderPolicyDeniedError(ProviderError):
    """Upstream security proxy (e.g., Lobster Trap) rejected the request."""

    def __init__(self, message: str = "", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.denied_message = message
        self.metadata = metadata or {}


@dataclass(frozen=True)
class CompletionResult:
    text: str
    provider: str
    model: str
    used_fallback: bool = False


class AIProvider(Protocol):
    name: str

    async def complete_text(
        self,
        prompt: str,
        *,
        declared_intent: str = "general",
        timeout_seconds: float = 30.0,
    ) -> CompletionResult:
        ...

    async def embed_text(
        self,
        text: str,
        *,
        task_type: str = "retrieval_document",
        dimension: int = 768,
        timeout_seconds: float = 30.0,
    ) -> tuple[List[float], str]:
        ...


def lexical_hash_embedding(text: str, dimension: int = 768) -> List[float]:
    """Deterministic L2-normalized bag-of-tokens hashing vector (offline only)."""
    if not (text or "").strip():
        return [0.0] * dimension
    counts: Dict[int, float] = {}
    for token in _TOKEN_RE.findall(text.lower()):
        idx = int(hashlib.sha256(token.encode("utf-8")).hexdigest()[:8], 16) % dimension
        counts[idx] = counts.get(idx, 0.0) + 1.0
    if not counts:
        return [0.0] * dimension
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    vec = [0.0] * dimension
    for idx, val in counts.items():
        vec[idx] = val / norm
    return vec


def normalize_embedding(embedding: List[float], target: int) -> List[float]:
    if not isinstance(embedding, list):
        return [0.0] * target
    if len(embedding) == target:
        return embedding
    if len(embedding) > target:
        return embedding[:target]
    return embedding + ([0.0] * (target - len(embedding)))


class OfflineDeterministicProvider:
    """Zero-network provider used when no live AI provider is configured."""

    name = "offline-deterministic"

    async def complete_text(
        self,
        prompt: str,
        *,
        declared_intent: str = "general",
        timeout_seconds: float = 30.0,
    ) -> CompletionResult:
        raise ProviderUnavailableError(
            "No external AI provider configured; using deterministic offline handling."
        )

    async def embed_text(
        self,
        text: str,
        *,
        task_type: str = "retrieval_document",
        dimension: int = 768,
        timeout_seconds: float = 30.0,
    ) -> tuple[List[float], str]:
        return lexical_hash_embedding(text, dimension=dimension), MODE_OFFLINE_LEXICAL


class GeminiGenAIProvider:
    """Adapter for the supported `google-genai` SDK (`from google import genai`).

    Imports `google.genai` lazily so offline environments and tests run cleanly
    even when the SDK is not installed. API key stays strictly server-side.
    """

    name = MODE_GEMINI_GENAI

    def __init__(self, api_key: str, model: str, embedding_model: str):
        self.api_key = api_key
        self.model = model
        self.embedding_model = embedding_model
        self._client: Any = None

    def _get_client(self) -> Any:
        if not self.api_key:
            raise ProviderUnavailableError("GEMINI_API_KEY is not configured.")
        if self._client is None:
            try:
                from google import genai  # type: ignore[import-not-found]
            except ImportError as exc:
                raise ProviderUnavailableError(
                    "google-genai SDK is not installed; install requirements/base.txt to enable live Gemini calls."
                ) from exc
            from google.genai import types

            transport_options = {"trust_env": False, "follow_redirects": False}
            self._client = genai.Client(
                api_key=self.api_key, vertexai=False,
                http_options=types.HttpOptions(
                    base_url="https://generativelanguage.googleapis.com", timeout=30_000,
                    client_args=transport_options, async_client_args=transport_options,
                ),
            )
        return self._client

    async def complete_text(
        self,
        prompt: str,
        *,
        declared_intent: str = "general",
        timeout_seconds: float = 30.0,
    ) -> CompletionResult:
        client = self._get_client()

        def _call():
            return client.models.generate_content(
                model=self.model,
                contents=redact_model_input(prompt),
            )

        try:
            response = await asyncio.wait_for(asyncio.to_thread(_call), timeout=timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise ProviderTimeoutError(f"Gemini request timed out after {timeout_seconds}s") from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise ProviderError(f"Gemini completion failed: {exc.__class__.__name__}") from exc

        text = (getattr(response, "text", None) or "").strip()
        return CompletionResult(text=text, provider=self.name, model=self.model)

    async def embed_text(
        self,
        text: str,
        *,
        task_type: str = "retrieval_document",
        dimension: int = 768,
        timeout_seconds: float = 30.0,
    ) -> tuple[List[float], str]:
        if not (text or "").strip():
            return [0.0] * dimension, self.embedding_model
        client = self._get_client()

        def _call():
            from google.genai import types  # type: ignore[import-not-found]
            return client.models.embed_content(
                model=self.embedding_model,
                contents=redact_model_input(text),
                config=types.EmbedContentConfig(
                    task_type=task_type.upper(),
                    output_dimensionality=dimension,
                ),
            )

        try:
            result = await asyncio.wait_for(asyncio.to_thread(_call), timeout=timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise ProviderTimeoutError(f"Gemini embedding timed out after {timeout_seconds}s") from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise ProviderError(f"Gemini embedding failed: {exc.__class__.__name__}") from exc

        embeddings = getattr(result, "embeddings", None) or []
        values = getattr(embeddings[0], "values", None) if embeddings else None
        if not values:
            raise ProviderError("Gemini embedding response contained no vector values.")
        return normalize_embedding(list(values), dimension), self.embedding_model


def validated_destination(base_url: str, *, loopback_only: bool = False) -> str:
    """Accept exact operator configuration, not URLs supplied by API requests."""
    try:
        endpoint = httpx.URL(base_url)
    except (ValueError, httpx.InvalidURL):
        raise ProviderUnavailableError("Invalid configured provider URL.") from None
    loopback = endpoint.host in {"127.0.0.1", "::1", "localhost"}
    if (
        not endpoint.host or endpoint.userinfo or endpoint.query or endpoint.fragment
        or (loopback_only and not loopback)
        or not (endpoint.scheme == "https" or (loopback and endpoint.scheme == "http"))
    ):
        raise ProviderUnavailableError("Unsafe configured provider URL.")
    return str(endpoint).rstrip("/")


class OpenAICompatibleProvider:
    """HTTP adapter for Lobster Trap proxy or optional local Ollama (`/v1/chat/completions`)."""

    name = MODE_OPENAI_COMPAT

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        agent_id: str = "dejavu-ops",
        include_lobstertrap_meta: bool = False,
    ):
        self.base_url = validated_destination(base_url)
        if api_key and not self.base_url.startswith("https://"):
            raise ProviderUnavailableError("Provider credentials require HTTPS.")
        self.model = model
        self.api_key = api_key
        self.agent_id = agent_id
        self.include_lobstertrap_meta = include_lobstertrap_meta

    async def complete_text(
        self,
        prompt: str,
        *,
        declared_intent: str = "general",
        timeout_seconds: float = 30.0,
    ) -> CompletionResult:
        url = f"{self.base_url}/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": redact_model_input(prompt)}],
        }
        if self.include_lobstertrap_meta:
            payload["_lobstertrap"] = {
                "declared_intent": declared_intent,
                "agent_id": self.agent_id,
            }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_seconds, connect=10.0), follow_redirects=False, trust_env=False
            ) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"Upstream chat completion timed out after {timeout_seconds}s") from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise ProviderError(f"Upstream chat completion failed: {exc.__class__.__name__}") from exc

        if not resp.is_success:
            raise ProviderError(f"Upstream HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError("Invalid chat completion JSON") from exc
        if not isinstance(data, dict):
            raise ProviderError("Invalid chat completion response shape")
        lt = data.get("_lobstertrap") or {}
        if not isinstance(lt, dict):
            raise ProviderError("Invalid policy response shape")
        if lt.get("verdict") and lt.get("verdict") != "ALLOW":
            msg = ""
            try:
                msg = ((data["choices"][0].get("message") or {}).get("content") or "").strip()
            except (KeyError, IndexError, TypeError):
                pass
            raise ProviderPolicyDeniedError(msg or "[LOBSTER TRAP] Request blocked by policy.", lt)

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Invalid chat completion response shape") from exc

        if not isinstance(content, str):
            raise ProviderError("Invalid chat completion content")
        return CompletionResult(text=content.strip(), provider=self.name, model=self.model)

    async def embed_text(
        self,
        text: str,
        *,
        task_type: str = "retrieval_document",
        dimension: int = 768,
        timeout_seconds: float = 30.0,
    ) -> tuple[List[float], str]:
        return lexical_hash_embedding(text, dimension=dimension), MODE_OFFLINE_LEXICAL


def build_default_provider() -> AIProvider:
    """Select configured provider deterministically without invoking network calls."""
    lt_base = (settings.LOBSTER_TRAP_BASE_URL or "").strip()
    if lt_base:
        return OpenAICompatibleProvider(
            base_url=lt_base,
            model=settings.GEMINI_MODEL,
            api_key=settings.LOBSTER_TRAP_API_KEY,
            include_lobstertrap_meta=True,
        )
    ollama_base = (getattr(settings, "OLLAMA_BASE_URL", "") or "").strip()
    if ollama_base:
        return OpenAICompatibleProvider(
            base_url=validated_destination(ollama_base, loopback_only=True),
            model=getattr(settings, "OLLAMA_MODEL", "") or "llama3.1:8b",
            include_lobstertrap_meta=False,
        )
    if (settings.GEMINI_API_KEY or "").strip():
        return GeminiGenAIProvider(
            api_key=settings.GEMINI_API_KEY,
            model=settings.GEMINI_MODEL,
            embedding_model=settings.GEMINI_EMBEDDING_MODEL,
        )
    return OfflineDeterministicProvider()
