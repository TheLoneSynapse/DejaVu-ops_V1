"""Hindsight agent memory integration for DejaVu Ops.

Retains incident events, approved lessons, and human feedback into a Hindsight
memory bank, and recalls/reflects on relevant historical context when new
actions are proposed. Falls back to an isolated in-memory store when
HINDSIGHT_BASE_URL is not configured so offline tests and local demos remain
functional.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from types import SimpleNamespace
from urllib.parse import quote

import httpx

from ..config import settings
from .ai_provider import ProviderUnavailableError, validated_destination
from .redaction import redact_model_input

logger = logging.getLogger(__name__)


def _keywords(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]{3,}", (text or "").lower())}


class _HindsightTransport:
    """The four Hindsight operations used here, with redirect-free transport."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    async def _request(self, method: str, bank_id: str, operation: str, payload: dict) -> dict:
        path = f"/v1/default/banks/{quote(bank_id, safe='')}{operation}"
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=15.0) as client:
            response = await client.request(method, self.base_url + path, headers=self.headers, json=payload)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Invalid Hindsight response shape.")
        return result

    async def acreate_bank(self, bank_id: str, **profile):
        return await self._request("PUT", bank_id, "", profile)

    async def aretain(self, bank_id: str, **item):
        response = await self._request("POST", bank_id, "/memories", {"items": [item], "async": False})
        if response.get("success") is False:
            raise ValueError("Hindsight rejected the memory item.")
        return response

    async def arecall(self, bank_id: str, **query):
        response = await self._request("POST", bank_id, "/memories/recall", query)
        return SimpleNamespace(results=[SimpleNamespace(**item) for item in response.get("results", [])])

    async def areflect(self, bank_id: str, **query):
        response = await self._request("POST", bank_id, "/reflect", query)
        return SimpleNamespace(**response)


class HindsightMemoryService:
    """Manages retain, recall, and reflect operations against Hindsight."""

    def __init__(self) -> None:
        self._client: Optional[_HindsightTransport] = None
        self._client_key: Optional[tuple[str, str]] = None
        self._bank_initialized: bool = False
        self._local_memories: List[Dict[str, Any]] = []
        self._retain_count: int = 0
        self._recall_count: int = 0
        self._reflect_count: int = 0
        self._last_error: Optional[str] = None

    @property
    def is_configured(self) -> bool:
        return bool((settings.HINDSIGHT_BASE_URL or "").strip())

    @property
    def bank_id(self) -> str:
        return (settings.HINDSIGHT_BANK_ID or "dejavu-ops").strip()

    def _get_client(self) -> Optional[_HindsightTransport]:
        if not self.is_configured:
            return None
        try:
            base_url = validated_destination(settings.HINDSIGHT_BASE_URL)
        except ProviderUnavailableError:
            self._last_error = "Unsafe Hindsight destination; cloud memory disabled."
            return None
        api_key = (settings.HINDSIGHT_API_KEY or "").strip()
        if api_key and not base_url.startswith("https://"):
            self._last_error = "Hindsight credentials require HTTPS."
            return None
        key = (base_url, api_key)
        if self._client is None or self._client_key != key:
            self._client = _HindsightTransport(base_url, api_key)
            self._client_key = key
            self._bank_initialized = False
        return self._client

    async def _ensure_bank(self, client: _HindsightTransport) -> None:
        if self._bank_initialized:
            return
        try:
            await client.acreate_bank(
                bank_id=self.bank_id,
                name="DejaVu Ops Incident Memory",
                mission=(
                    "Remember production incidents, deployment rollouts, database "
                    "connection-pool failures, reviewed engineering lessons, and "
                    "human Useful/Irrelevant feedback to prevent repeat outages."
                ),
            )
            self._bank_initialized = True
        except Exception as exc:
            # Do not mark initialized on failure so transient outages can recover.
            self._last_error = type(exc).__name__
            logger.warning("Hindsight ensure_bank failed: %s", type(exc).__name__)

    async def retain_text(
        self,
        content: str,
        *,
        context: str = "incident-ops",
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, str]] = None,
        document_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Store a memory item in Hindsight (or local fallback if unconfigured)."""
        clean_content = redact_model_input(content or "").strip()
        context = redact_model_input(context)
        if not clean_content:
            return {"retained": False, "mode": "skipped", "reason": "empty content"}

        clean_tags = [redact_model_input(t) for t in (tags or []) if t]
        clean_meta = {redact_model_input(str(k)): redact_model_input(str(v)) for k, v in (metadata or {}).items() if v is not None}

        client = self._get_client()
        if client is None:
            self._local_memories.append(
                {
                    "content": clean_content,
                    "context": context,
                    "tags": clean_tags,
                    "metadata": clean_meta,
                    "document_id": document_id,
                }
            )
            self._retain_count += 1
            return {
                "retained": True,
                "persisted": False,
                "cached": True,
                "mode": "local-fallback",
                "bank_id": self.bank_id,
            }

        try:
            await self._ensure_bank(client)
            await client.aretain(
                bank_id=self.bank_id,
                content=clean_content,
                context=context,
                tags=clean_tags or None,
                metadata=clean_meta or None,
                document_id=document_id,
            )
            self._retain_count += 1
            self._last_error = None
            return {
                "retained": True,
                "persisted": True,
                "cached": False,
                "mode": "hindsight",
                "bank_id": self.bank_id,
            }
        except Exception as exc:
            self._last_error = type(exc).__name__
            logger.warning("Hindsight retain failed (cached locally, NOT persisted): %s", type(exc).__name__)
            self._local_memories.append(
                {
                    "content": clean_content,
                    "context": context,
                    "tags": clean_tags,
                    "metadata": clean_meta,
                    "document_id": document_id,
                }
            )
            return {
                "retained": False,
                "persisted": False,
                "cached": True,
                "mode": "unavailable",
                "bank_id": self.bank_id,
                "error": str(exc),
            }

    async def retain_event(
        self,
        incident_id: str,
        event_type: str,
        content: str,
        *,
        actor: Optional[str] = None,
        source: Optional[str] = None,
        service: Optional[str] = None,
        environment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Retain an incident timeline event in Hindsight."""
        summary = (
            f"[{event_type.upper()}] (incident={incident_id}, actor={actor or 'unknown'}, "
            f"source={source or 'unknown'}): {content}"
        )
        tags = [f"incident:{incident_id}", f"event_type:{event_type}"]
        meta = {
            "incident_id": str(incident_id),
            "event_type": str(event_type),
            "actor": str(actor or ""),
            "source": str(source or ""),
        }
        if service:
            tags.append(f"service:{service.lower()}")
            meta["service"] = service.lower()
        if environment:
            tags.append(f"env:{environment.lower()}")
            meta["environment"] = environment.lower()
        return await self.retain_text(
            summary,
            context=f"incident:{incident_id}",
            tags=tags,
            metadata=meta,
        )

    async def retain_lesson(
        self,
        *,
        experience_id: str,
        title: str,
        summary: str,
        evidence: str,
        resolution: str,
        lessons: str,
        service: str,
        environment: str,
        reviewer: str,
    ) -> Dict[str, Any]:
        """Retain a workspace-approved engineering lesson into Hindsight."""
        content = (
            f"Approved Lesson ({service}/{environment}): {title}\n"
            f"Summary: {summary}\n"
            f"Evidence: {evidence}\n"
            f"Resolution: {resolution}\n"
            f"Lessons: {lessons}\n"
            f"Reviewed by: {reviewer}"
        )
        return await self.retain_text(
            content,
            context=f"approved-lesson:{service}:{environment}",
            tags=[
                "kind:approved-lesson",
                f"service:{service}",
                f"env:{environment}",
                f"experience:{experience_id}",
            ],
            metadata={
                "experience_id": str(experience_id),
                "service": service,
                "environment": environment,
                "reviewer": reviewer,
            },
            document_id=f"experience-{experience_id}",
        )

    async def retain_feedback(
        self,
        *,
        warning_id: str,
        experience_id: str,
        title: str,
        feedback: str,
        service: Optional[str] = None,
        environment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Retain team Useful/Irrelevant feedback so Hindsight adapts over time."""
        scope = f"{service}/{environment}" if service and environment else "global"
        content = (
            f"Human Feedback ({feedback.upper()}) on lesson '{title}' "
            f"(experience={experience_id}, scope={scope}, warning={warning_id})."
        )
        tags = ["kind:feedback", f"feedback:{feedback}", f"experience:{experience_id}"]
        if service:
            tags.append(f"service:{service}")
        if environment:
            tags.append(f"env:{environment}")
        return await self.retain_text(
            content,
            context=f"feedback:{scope}",
            tags=tags,
            metadata={
                "warning_id": str(warning_id),
                "experience_id": str(experience_id),
                "feedback": str(feedback),
            },
        )

    async def recall_for_action(
        self,
        query: str,
        *,
        service: Optional[str] = None,
        environment: Optional[str] = None,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        """Recall relevant historical incidents, lessons, and feedback from Hindsight."""
        clean_query = redact_model_input(query or "").strip()
        if not clean_query or not service or not environment:
            return []

        tags = []
        if service:
            tags.append(f"service:{service}")
        if environment:
            tags.append(f"env:{environment}")

        client = self._get_client()
        if client is not None:
            try:
                await self._ensure_bank(client)
                response = await client.arecall(
                    bank_id=self.bank_id,
                    query=clean_query,
                    tags=tags or None,
                    tags_match="all_strict" if tags else "any",
                )
                self._recall_count += 1
                self._last_error = None
                results = getattr(response, "results", None) or []
                formatted = []
                for item in results[:limit]:
                    formatted.append(
                        {
                            "text": getattr(item, "text", str(item)),
                            "type": getattr(item, "type", "memory"),
                            "context": getattr(item, "context", None),
                            "source": "hindsight",
                        }
                    )
                return formatted
            except Exception as exc:
                self._last_error = type(exc).__name__
                logger.warning("Hindsight recall failed (using local fallback): %s", type(exc).__name__)

        # Deterministic local fallback for offline tests/demos
        self._recall_count += 1
        q_tokens = _keywords(clean_query)
        scored = []
        for entry in self._local_memories:
            if tags and not all(t in entry["tags"] for t in tags):
                continue
            overlap = len(q_tokens & _keywords(entry["content"]))
            if overlap > 0:
                scored.append((overlap, entry))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {
                "text": entry["content"],
                "type": "local-memory",
                "context": entry["context"],
                "source": "local-fallback",
                "overlap": overlap,
            }
            for overlap, entry in scored[:limit]
        ]

    async def reflect_on_incident(
        self,
        query: str,
        *,
        context: Optional[str] = None,
        service: Optional[str] = None,
        environment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Synthesize a memory-backed answer using Hindsight's reflect API."""
        clean_query = redact_model_input(query or "").strip()
        if not clean_query or not service or not environment:
            return {"answer": "", "source": "skipped", "memories_used": 0}
        context = redact_model_input(context) if context is not None else None

        tags = []
        if service:
            tags.append(f"service:{service}")
        if environment:
            tags.append(f"env:{environment}")

        client = self._get_client()
        if client is not None:
            try:
                await self._ensure_bank(client)
                response = await client.areflect(
                    bank_id=self.bank_id,
                    query=clean_query,
                    context=context,
                    tags=tags or None,
                    tags_match="all_strict" if tags else "any",
                )
                self._reflect_count += 1
                self._last_error = None
                text = getattr(response, "text", None) or str(response)
                return {
                    "answer": text,
                    "source": "hindsight",
                    "bank_id": self.bank_id,
                }
            except Exception as exc:
                self._last_error = type(exc).__name__
                logger.warning("Hindsight reflect failed (using local fallback): %s", type(exc).__name__)

        self._reflect_count += 1
        recalled = await self.recall_for_action(
            clean_query, service=service, environment=environment, limit=3
        )
        if not recalled:
            return {
                "answer": "No prior matching incident memories found yet. Actions and outcomes recorded now will be retained for future incidents.",
                "source": "local-fallback",
                "memories_used": 0,
                "bank_id": self.bank_id,
            }
        bullets = "\n".join(f"- {m['text'][:220]}" for m in recalled)
        return {
            "answer": f"Based on {len(recalled)} retained incident memories:\n{bullets}",
            "source": "local-fallback",
            "memories_used": len(recalled),
            "bank_id": self.bank_id,
        }

    def get_status(self) -> Dict[str, Any]:
        return {
            "configured": self.is_configured,
            "mode": "hindsight" if self.is_configured else "local-fallback",
            "bank_id": self.bank_id,
            "retain_count": self._retain_count,
            "recall_count": self._recall_count,
            "reflect_count": self._reflect_count,
            "local_memory_count": len(self._local_memories),
            "last_error": self._last_error,
        }


hindsight_service = HindsightMemoryService()
