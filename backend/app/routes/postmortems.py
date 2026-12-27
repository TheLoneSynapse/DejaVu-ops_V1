from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from uuid import UUID
import logging

from ..security import require_api_auth
from ..services import local_incidents, runtime
from ..websocket.manager import ws_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/postmortems", tags=["postmortems"], dependencies=[Depends(require_api_auth)])

memory = runtime.get_memory()
gemini = runtime.get_gemini()
postmortem_engine = runtime.get_postmortem_engine()


@router.post("/generate/{incident_id}")
async def generate_postmortem(incident_id: UUID):
    if local_incidents.offline_incidents() and getattr(memory, "_client", False) is None:
        raise HTTPException(503, "Post-mortems require the configured incident database.")
    try:
        postmortem = await postmortem_engine.generate_post_mortem(incident_id)
        await ws_manager.send_postmortem(str(incident_id), postmortem)
        return postmortem
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        logger.exception("Failed to generate post-mortem for %s", incident_id)
        raise HTTPException(status_code=500, detail="Failed to generate post-mortem.")


@router.get("/incident/{incident_id}")
async def get_postmortem(incident_id: UUID):
    if local_incidents.offline_incidents() and getattr(memory, "_client", False) is None:
        raise HTTPException(503, "Post-mortems require the configured incident database.")
    postmortem = await memory.get_post_mortem(incident_id)
    if not postmortem:
        raise HTTPException(status_code=404, detail="Post-mortem not found")

    incident = await memory.get_incident(incident_id)
    if not incident:
        return postmortem
    return postmortem_engine.annotate(incident, postmortem)


@router.get("/incident/{incident_id}/markdown", response_class=PlainTextResponse)
async def export_postmortem_markdown(incident_id: UUID):
    if local_incidents.offline_incidents() and getattr(memory, "_client", False) is None:
        raise HTTPException(503, "Post-mortems require the configured incident database.")
    try:
        markdown = await postmortem_engine.export_as_markdown(incident_id)
        return PlainTextResponse(
            content=markdown,
            headers={"Content-Disposition": f"attachment; filename=postmortem_{incident_id}.md"},
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
