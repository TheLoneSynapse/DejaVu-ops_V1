import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Optional
from uuid import UUID

from ..security import require_api_auth
from ..models.event import Event, EventCreate, EventType, EventSource
from ..config import settings
from ..services import local_incidents, runtime
from ..websocket.manager import ws_manager

router = APIRouter(prefix="/api/events", tags=["events"], dependencies=[Depends(require_api_auth)])

memory = runtime.get_memory()
pipeline = runtime.get_pipeline()
logger = logging.getLogger(__name__)


class TextEventRequest(BaseModel):
    incident_id: UUID
    content: str = Field(..., min_length=1, max_length=50000)
    source: EventSource = EventSource.SLACK
    actor: Optional[str] = Field(default=None, max_length=120)


class TextEventResponse(BaseModel):
    events: List[Dict[str, Any]]
    warnings: List[Dict[str, Any]] = Field(default_factory=list)
    co_responder: Optional[Dict[str, Any]] = None
    experience_warnings: List[Dict[str, Any]] = Field(default_factory=list)
    hindsight_memories: List[Dict[str, Any]] = Field(default_factory=list)
    prediction: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

MAX_IMAGE_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MiB
_IMAGE_MAGIC = (
    b"\x89PNG\r\n\x1a\n",  # PNG
    b"\xff\xd8\xff",       # JPEG
    b"RIFF",               # WEBP (validated below)
    b"GIF87a", b"GIF89a",  # GIF
)


async def _ingest_screen_text(
    incident_id: UUID,
    text: str,
    source: EventSource,
    actor: Optional[str] = None,
) -> List[Event]:
    """Save OCR text from a screen frame as incident events.

    PrivacyPipeline redacts the text first (defence in depth when the frame was
    OCR'd here rather than by the local capture agent), then the text pipeline
    classifies it. That classifier already falls back to a heuristic, so a
    readable frame still lands as events instead of an empty capture.
    """
    try:
        redacted, _ = await asyncio.to_thread(pipeline.privacy.redact_text, text)
    except Exception:
        logger.exception("Privacy redaction failed for screen capture")
        return []

    content = (redacted or "").strip()
    if not content:
        return []

    try:
        result = await pipeline.process_text_event(
            incident_id=incident_id,
            content=content,
            source=source,
            actor=actor or "screen-ocr",
        )
    except Exception:
        logger.exception("Screen text pipeline failed")
        return []

    events = list(result.get("events") or [])
    if not events:
        logger.warning("Screen OCR text produced no events for incident %s", incident_id)
    return events


@router.post("/text", response_model=TextEventResponse)
async def create_text_event(payload: TextEventRequest):
    """Ingest a text event via JSON body (keeps sensitive content out of URLs)."""
    result = await pipeline.process_text_event(
        incident_id=payload.incident_id,
        content=payload.content,
        source=payload.source,
        actor=payload.actor,
    )

    events = result.get("events", [])
    prediction = result.get("prediction", None)

    for event in events:
        await ws_manager.send_event(
            str(payload.incident_id), event.model_dump(mode="json")
        )

    return TextEventResponse(
        events=[e.model_dump(mode="json") for e in events],
        warnings=list(result.get("warnings") or []),
        co_responder=result.get("co_responder"),
        experience_warnings=list(result.get("experience_warnings") or []),
        hindsight_memories=list(result.get("hindsight_memories") or []),
        prediction=prediction,
        error=result.get("error"),
    )


@router.post("/image")
async def create_image_event(
    incident_id: UUID,
    image: UploadFile = File(...),
    source: EventSource = EventSource.SCREEN,
    actor: Optional[str] = None,
    redacted_text: Optional[str] = Form(None),
):
    """Accept a screen frame, but never use its pixels as model context.

    The frame is OCR'd and redacted here (the local capture agent already did the
    same before uploading). Only sanitized text is classified, embedded and
    stored; the image bytes are discarded after local processing.
    """
    if not settings.SCREEN_CAPTURE_ENABLED:
        raise HTTPException(503, "Screen image ingestion is disabled.")
    image_data = await image.read(MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(image_data) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds the 10 MiB limit.")
    is_webp = image_data.startswith(b"RIFF") and image_data[8:12] == b"WEBP"
    if image_data and not (is_webp or any(image_data.startswith(sig) for sig in _IMAGE_MAGIC if sig != b"RIFF")):
        raise HTTPException(status_code=415, detail="Unsupported image format.")

    text = (redacted_text or "").strip()
    if text:
        try:
            text, _ = await asyncio.to_thread(pipeline.privacy.redact_text, text)
        except Exception:
            logger.exception("Redaction of supplied screen text failed")
            raise HTTPException(
                status_code=422,
                detail="screen text could not be redacted safely; nothing was sent",
            )
        events = await _ingest_screen_text(incident_id, text, source, actor)
        prediction = None
    else:
        result = await pipeline.process_image_event(
            incident_id=incident_id,
            image_data=image_data,
            source=source,
            actor=actor,
        )
        if result.get("error"):
            raise HTTPException(status_code=422, detail=result["error"])
        events = list(result.get("events") or [])
        prediction = None

    for event in events:
        await ws_manager.send_event(
            str(incident_id), event.model_dump(mode="json")
        )

    return {
        "events": [e.model_dump(mode="json") for e in events],
        "prediction": prediction,
    }


@router.get("/incident/{incident_id}", response_model=List[Event])
async def get_events_for_incident(
    incident_id: UUID,
    event_type: Optional[EventType] = None,
):
    if local_incidents.offline_incidents():
        await asyncio.to_thread(local_incidents.get, incident_id)
        return []
    return await memory.get_events(incident_id, event_type)


@router.get("/incident/{incident_id}/analysis")
async def get_ai_analysis(incident_id: UUID):
    try:
        analysis = await pipeline.get_ai_analysis(incident_id)
        return {"analysis": analysis}
    except Exception:
        logger.exception("Analysis failed for incident %s", incident_id)
        raise HTTPException(status_code=500, detail="Analysis failed.")
