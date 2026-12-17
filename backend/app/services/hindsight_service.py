"""Hindsight agent memory integration for DejaVu Ops.

Retains incident events, approved lessons, and human feedback into a Hindsight
memory bank, and recalls/reflects on relevant historical context when new
actions are proposed. Falls back to an isolated in-memory store when
HINDSIGHT_BASE_URL is not configured so offline tests and local demos remain
functional.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional

from hindsight_client import Hindsight

from ..config import settings

logger = logging.getLogger(__name__)


def _keywords(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]{3,}", (text or "").lower())}


class HindsightMemoryService:
    """Manages retain, recall, and reflect operations against Hindsight."""

    def __init__(self) -> None:
        self._client: Optional[Hindsight] = None
        self._client_key: Optional[tuple[str, str, int]] = None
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

    def _get_client(self) -> Optional[Hindsight]:
        if not self.is_configured:
            return None
        base_url = settings.HINDSIGHT_BASE_URL.strip()
        api_key = (settings.HINDSIGHT_API_KEY or "").strip()
        try:
            loop_id = id(asyncio.get_running_loop())
        except RuntimeError:
            loop_id = 0
        key = (base_url, api_key, loop_id)
        if self._client is None or self._client_key != key:
            self._client = Hindsight(
                base_url=base_url,
                api_key=api_key or None,
                timeout=15.0,
            )
            self._client_key = key
            self._bank_initialized = False
        return self._client

    async def _ensure_bank(self, client: Hindsight) -> None:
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
            # Bank creation may be idempotent or already provisioned; log and proceed.
            logger.debug("Hindsight ensure_bank note: %s", exc)
            self._bank_initialized = True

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
        clean_content = (content or "").strip()
        if not clean_content:
            return {"retained": False, "mode": "skipped", "reason": "empty content"}

        clean_tags = [t for t in (tags or []) if t]
        clean_meta = {str(k): str(v) for k, v in (metadata or {}).items() if v is not None}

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
            return {"retained": True, "mode": "local-fallback", "bank_id": self.bank_id}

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
            return {"retained": True, "mode": "hindsight", "bank_id": self.bank_id}
        except Exception as exc:
            self._last_error = str(exc)
            logger.warning("Hindsight retain failed (falling back locally): %s", exc)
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
                "retained": True,
                "mode": "local-fallback",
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
    ) -> Dict[str, Any]:
        """Retain an incident timeline event in Hindsight."""
        summary = (
            f"[{event_type.upper()}] (incident={incident_id}, actor={actor or 'unknown'}, "
            f"source={source or 'unknown'}): {content}"
        )
        return await self.retain_text(
            summary,
            context=f"incident:{incident_id}",
            tags=[f"incident:{incident_id}", f"event_type:{event_type}"],
            metadata={
                "incident_id": str(incident_id),
                "event_type": str(event_type),
                "actor": str(actor or ""),
                "source": str(source or ""),
            },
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
        clean_query = (query or "").strip()
        if not clean_query:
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
                self._last_error = str(exc)
                logger.warning("Hindsight recall failed (using local fallback): %s", exc)

        # Deterministic local fallback for offline tests/demos
        self._recall_count += 1
        q_tokens = _keywords(clean_query)
        scored = []
        for entry in self._local_memories:
            if tags and not any(t in entry["tags"] for t in tags):
                # Still allow general incident memories if no tag-scoped hits exist
                pass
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
        clean_query = (query or "").strip()
        if not clean_query:
            return {"answer": "", "source": "skipped", "memories_used": 0}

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
                self._last_error = str(exc)
                logger.warning("Hindsight reflect failed (using local fallback): %s", exc)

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
