"""Authentication helpers for network probe API endpoints."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import Header, HTTPException, Request, status

from app.config import settings
from app.services.log_sanitizer import redact_sensitive_text

logger = logging.getLogger(__name__)


def resolve_probe_api_key(header_value: Optional[str]) -> str:
    """Accept the probe API key only from the X-API-Key header."""
    if header_value and header_value.strip():
        return header_value.strip()
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="API key mancante (header %s)" % settings.API_KEY_HEADER,
    )


def log_probe_auth_failure(reason: str, *, request: Optional[Request] = None) -> None:
    """Log probe auth failures without leaking credentials."""
    client = request.client.host if request and request.client else "unknown"
    logger.warning(
        "Probe authentication failed: %s (client=%s)",
        redact_sensitive_text(reason),
        client,
    )


async def get_probe_api_key(
    request: Request,
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
) -> str:
    """FastAPI dependency: extract probe API key from the X-API-Key header."""
    return resolve_probe_api_key(x_api_key)
