import asyncio
import logging
from uuid import UUID

from fastapi import HTTPException
from ..services import local_incidents, runtime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from ..security import validate_websocket_auth
from ..websocket.manager import ws_manager

logger = logging.getLogger(__name__)
router = APIRouter(tags=["websocket"])


@router.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    ok, subprotocol, close_code, reason = validate_websocket_auth(websocket)
    if not ok:
        await websocket.close(code=close_code, reason=reason)
        return
    if subprotocol:
        await websocket.accept(subprotocol=subprotocol)
        ws_manager.register_accepted(websocket, client_id)
    else:
        await ws_manager.connect(websocket, client_id)
    try:
        while True:
            data = await websocket.receive_json()
            if not isinstance(data, dict) or data.get("action") not in ("subscribe_incident", "unsubscribe_incident"):
                await websocket.close(code=1008)
                break
            try:
                incident_id = UUID(data.get("incident_id", ""))
            except (ValueError, TypeError, AttributeError):
                await websocket.close(code=1008)
                break
            incident_key = str(incident_id)
            if data["action"] == "unsubscribe_incident":
                await ws_manager.unsubscribe_from_incident(websocket, incident_key)
                await websocket.send_json({"type": "unsubscribed", "incident_id": incident_key})
                continue
            try:
                if local_incidents.offline_incidents():
                    incident = await asyncio.to_thread(local_incidents.get, incident_id)
                else:
                    incident = await runtime.get_memory().get_incident(incident_id)
            except HTTPException:
                incident = None
            if incident is None:
                await websocket.send_json({"type": "subscription_denied"})
                continue
            await ws_manager.subscribe_to_incident(websocket, incident_key)
            await websocket.send_json({"type": "subscribed", "incident_id": incident_key})
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception as exc:
        logger.warning("WebSocket handling failed: %s", type(exc).__name__)
    finally:
        await ws_manager.disconnect(websocket, client_id)
