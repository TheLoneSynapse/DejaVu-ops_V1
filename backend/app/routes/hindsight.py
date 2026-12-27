"""API routes for inspecting and querying Hindsight agent memory."""

from typing import List, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..security import require_admin_auth, require_api_auth, require_memory_scope
from ..services.hindsight_service import hindsight_service
from ..services.privacy_pipeline import _credential_redactions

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


@router.get("/status", summary="Hindsight memory bank status and operation counters", dependencies=[Depends(require_api_auth)])
async def get_hindsight_status():
    return hindsight_service.get_status()


@router.post("/retain", summary="Retain an incident observation or lesson in Hindsight", dependencies=[Depends(require_admin_auth)])
async def retain_memory(body: RetainRequest):
    service = (body.service or "local").strip().lower()
    environment = (body.environment or "local").strip().lower()
    tags = [tag for tag in body.tags if not tag.lower().startswith(("service:", "env:"))]
    tags.extend([f"service:{service}", f"env:{environment}"])
    safe_content, _ = _credential_redactions(body.content)
    return await hindsight_service.retain_text(
        safe_content,
        context=body.context,
        tags=tags,
    )


@router.post("/recall", summary="Recall relevant incident memories from Hindsight", dependencies=[Depends(require_api_auth)])
async def recall_memories(body: RecallRequest):
    require_memory_scope(body.service or "local", body.environment or "local")
    results = await hindsight_service.recall_for_action(
        body.query,
        service=body.service or "local",
        environment=body.environment or "local",
        limit=body.limit,
    )
    return {"query": body.query, "count": len(results), "results": results}


@router.post("/reflect", summary="Synthesize a memory-backed recommendation via Hindsight reflect", dependencies=[Depends(require_api_auth)])
async def reflect_memories(body: ReflectRequest):
    require_memory_scope(body.service or "local", body.environment or "local")
    return await hindsight_service.reflect_on_incident(
        body.query,
        context=body.context,
        service=body.service or "local",
        environment=body.environment or "local",
    )
