"""API routes for inspecting and querying Hindsight agent memory."""

from typing import List, Optional
from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..services.hindsight_service import hindsight_service

router = APIRouter(prefix="/api/hindsight", tags=["hindsight"])


class RetainRequest(BaseModel):
    content: str = Field(..., min_length=1)
    context: str = "manual-note"
    tags: List[str] = Field(default_factory=list)
    service: Optional[str] = None
    environment: Optional[str] = None


class RecallRequest(BaseModel):
    query: str = Field(..., min_length=1)
    service: Optional[str] = None
    environment: Optional[str] = None
    limit: int = Field(default=5, ge=1, le=20)


class ReflectRequest(BaseModel):
    query: str = Field(..., min_length=1)
    context: Optional[str] = None
    service: Optional[str] = None
    environment: Optional[str] = None


@router.get("/status", summary="Hindsight memory bank status and operation counters")
async def get_hindsight_status():
    return hindsight_service.get_status()


@router.post("/retain", summary="Retain an incident observation or lesson in Hindsight")
async def retain_memory(body: RetainRequest):
    tags = list(body.tags)
    if body.service:
        tags.append(f"service:{body.service}")
    if body.environment:
        tags.append(f"env:{body.environment}")
    return await hindsight_service.retain_text(
        body.content,
        context=body.context,
        tags=tags,
    )


@router.post("/recall", summary="Recall relevant incident memories from Hindsight")
async def recall_memories(body: RecallRequest):
    results = await hindsight_service.recall_for_action(
        body.query,
        service=body.service,
        environment=body.environment,
        limit=body.limit,
    )
    return {"query": body.query, "count": len(results), "results": results}


@router.post("/reflect", summary="Synthesize a memory-backed recommendation via Hindsight reflect")
async def reflect_memories(body: ReflectRequest):
    return await hindsight_service.reflect_on_incident(
        body.query,
        context=body.context,
        service=body.service,
        environment=body.environment,
    )
