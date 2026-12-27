"""Embeddings for incident memory using `ai_provider` (`google-genai`).

Migrated off end-of-support `google-generativeai`. Storage stays at
`settings.EMBEDDING_DIMENSION` (768). When no live provider is configured or the
request fails/times out, the service degrades to a deterministic *lexical*
hashing vector and labels `self.mode` honestly — never fabricating random
vectors that masquerade as semantic similarity.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from ..config import settings
from .ai_provider import (
    AIProvider,
    MODE_OFFLINE_LEXICAL,
    ProviderError,
    build_default_provider,
    lexical_hash_embedding,
    normalize_embedding,
)

from .redaction import redact_model_input

logger = logging.getLogger(__name__)

DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
MODE_API = "gemini-embedding-001"
MODE_LEXICAL = MODE_OFFLINE_LEXICAL


class EmbeddingService:
    def __init__(self, model: Optional[str] = None, provider: Optional[AIProvider] = None):
        self.model = model or getattr(settings, "GEMINI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
        self.provider: AIProvider = provider or build_default_provider()
        self.mode = "not-used-yet"
        self._logged_fallback_warning = False

    async def get_embedding(self, text: str, task_type: str = "retrieval_document") -> List[float]:
        if not (text or "").strip():
            return self._get_zero_embedding()
        try:
            vector, mode = await self.provider.embed_text(
                redact_model_input(text),
                task_type=task_type,
                dimension=settings.EMBEDDING_DIMENSION,
                timeout_seconds=30.0,
            )
            self.mode = MODE_API if mode == self.model else mode
            return self._normalize_embedding(vector)
        except ProviderError as exc:
            self._log_fallback_once(exc)
            self.mode = MODE_LEXICAL
            return self._lexical_embedding(text)
        except Exception as exc:
            self._log_fallback_once(exc)
            self.mode = MODE_LEXICAL
            return self._lexical_embedding(text)

    async def get_batch_embeddings(self, texts: List[str], task_type: str = "retrieval_document") -> List[List[float]]:
        embeddings = []
        for text in texts:
            embeddings.append(await self.get_embedding(text, task_type=task_type))
        return embeddings

    def _get_zero_embedding(self) -> List[float]:
        return [0.0] * settings.EMBEDDING_DIMENSION

    def _normalize_embedding(self, embedding: List[float]) -> List[float]:
        return normalize_embedding(embedding, settings.EMBEDDING_DIMENSION)

    def _lexical_embedding(self, text: str) -> List[float]:
        """Deterministic bag-of-tokens hashing, L2-normalised (offline only)."""
        return lexical_hash_embedding(text, dimension=settings.EMBEDDING_DIMENSION)

    def _log_fallback_once(self, error: Exception) -> None:
        if self._logged_fallback_warning:
            return
        self._logged_fallback_warning = True
        logger.warning(
            "Embedding API unavailable with %s (%s). Retrieval now uses a labelled lexical "
            "fallback, not semantic similarity.",
            self.model,
            error,
        )
