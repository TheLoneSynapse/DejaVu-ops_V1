"""Fail-closed authentication and authorization helpers for DejaVu Ops.

Security properties:
- Every protected endpoint fails CLOSED (HTTP 503) when its required secret is
  not configured. There is no anonymous fallback default.
- Tokens are compared with `hmac.compare_digest` in constant time.
- Distinct secrets enforce separation of duties:
  - API_ACCESS_TOKEN: workspace/operator REST + WebSocket access
  - ADMIN_API_TOKEN: administrative mutations (rule adoption, notification
    config/test, incident deletion, direct memory writes, lesson deletion)
  - EXPERIENCE_REVIEW_SECRET: lesson approval/revocation
  - NOTIFICATION_SECRET: CI notification event ingestion
- Tokens are accepted only via HTTP headers (or WebSocket subprotocol), never
  via URL query parameters, preventing leakage into access/proxy logs.
"""

from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Header, HTTPException, WebSocket

from .config import settings


def _constant_time_equals(presented: Optional[str], expected: Optional[str]) -> bool:
    if not presented or not expected:
        return False
    return hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def require_api_auth(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> str:
    """Require valid API_ACCESS_TOKEN (fail-closed if unconfigured)."""
    expected = (settings.API_ACCESS_TOKEN or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Service authorization is not configured (set API_ACCESS_TOKEN on the backend).",
        )
    presented = _extract_bearer(authorization) or (x_api_key.strip() if x_api_key else None)
    if not _constant_time_equals(presented, expected):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid API access credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return "api-user"


def require_memory_scope(service: str, environment: str) -> None:
    scope = f"{service.strip().lower()}/{environment.strip().lower()}"
    if "/" in service or "/" in environment or scope not in settings.OPERATOR_MEMORY_SCOPES:
        raise HTTPException(status_code=403, detail="Incident memory scope is not authorized.")


def require_admin_auth(
    authorization: Optional[str] = Header(default=None),
    x_admin_token: Optional[str] = Header(default=None),
) -> str:
    """Require valid ADMIN_API_TOKEN (never accepts API_ACCESS_TOKEN)."""
    expected = (settings.ADMIN_API_TOKEN or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Administrative authorization is not configured (set ADMIN_API_TOKEN on the backend).",
        )
    if _constant_time_equals(expected, (settings.API_ACCESS_TOKEN or "").strip()):
        raise HTTPException(status_code=503, detail="Administrator and operator credentials must differ.")
    presented = (x_admin_token.strip() if x_admin_token else None) or _extract_bearer(authorization)
    if not _constant_time_equals(presented, expected):
        raise HTTPException(
            status_code=403,
            detail="Missing or invalid administrative credentials.",
        )
    return "admin"


def require_demo_enabled() -> None:
    """Block demo seeding/replay endpoints unless explicitly enabled."""
    if not settings.ENABLE_DEMO_ROUTES:
        raise HTTPException(
            status_code=403,
            detail="Demo endpoints are disabled. Set ENABLE_DEMO_ROUTES=true only in isolated environments.",
        )


def require_review_secret(
    x_experience_review_key: Optional[str] = Header(default=None),
) -> str:
    """Require valid EXPERIENCE_REVIEW_SECRET for lesson approvals/revocations."""
    expected = (settings.EXPERIENCE_REVIEW_SECRET or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Set EXPERIENCE_REVIEW_SECRET on the backend to enable workspace review.",
        )
    if any(_constant_time_equals(expected, token.strip()) for token in (settings.API_ACCESS_TOKEN, settings.ADMIN_API_TOKEN)):
        raise HTTPException(status_code=503, detail="Reviewer credential must be distinct.")
    if not _constant_time_equals(x_experience_review_key, expected):
        raise HTTPException(status_code=403, detail="Invalid workspace review key.")
    return "reviewer"


def require_notification_secret(
    x_notification_secret: Optional[str] = Header(default=None, alias="X-Notification-Secret"),
) -> str:
    """Require valid NOTIFICATION_SECRET for CI notification ingest."""
    expected = (settings.NOTIFICATION_SECRET or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Notifications are unavailable: NOTIFICATION_SECRET is not configured.",
        )
    if not _constant_time_equals(x_notification_secret, expected):
        raise HTTPException(status_code=401, detail="Missing or invalid notification secret.")
    return "notifier"


def _extract_ws_subprotocol_token(websocket: WebSocket) -> Optional[str]:
    proto_header = websocket.headers.get("sec-websocket-protocol", "")
    for raw in proto_header.split(","):
        item = raw.strip()
        if item.startswith("bearer.") and len(item) > len("bearer."):
            return item[len("bearer."):]
    return None


def is_allowed_ws_origin(origin: Optional[str]) -> bool:
    if not origin:
        # Non-browser clients may omit Origin; browsers always send Origin.
        return True
    normalized = origin.rstrip("/")
    allowed = {o.rstrip("/") for o in (settings.CORS_ORIGINS or [])}
    return normalized in allowed


def validate_websocket_auth(websocket: WebSocket) -> tuple[bool, Optional[str], int, str]:
    """Authenticate a WebSocket upgrade without accepting secrets in query URLs.

    Returns (ok, selected_subprotocol, close_code, reason).
    """
    expected = (settings.API_ACCESS_TOKEN or "").strip()
    if not expected:
        return False, None, 1011, "WebSocket authorization is not configured"

    origin = websocket.headers.get("origin")
    if not is_allowed_ws_origin(origin):
        return False, None, 1008, "Origin not allowed"

    subproto_token = _extract_ws_subprotocol_token(websocket)
    protocols = {item.strip() for item in websocket.headers.get("sec-websocket-protocol", "").split(",")}
    selected_subprotocol = "dejavu.v1" if "dejavu.v1" in protocols else None
    presented = (
        _extract_bearer(websocket.headers.get("authorization"))
        or (websocket.headers.get("x-api-key") or "").strip()
        or subproto_token
    )
    if not _constant_time_equals(presented, expected):
        return False, None, 1008, "Unauthorized"

    return True, selected_subprotocol, 1000, "OK"
