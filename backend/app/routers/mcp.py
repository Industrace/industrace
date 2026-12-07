"""Streamable-HTTP MCP endpoint authenticated with External API keys."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.errors.error_codes import ErrorCode
from app.errors.exceptions import ErrorCodeException
from app.services.api_auth import require_read_scope
from app.services.mcp_protocol import (
    DEFAULT_PROTOCOL_VERSION,
    SERVER_NAME,
    SERVER_VERSION,
    TOOLS,
    handle_mcp_payload,
)
from app.services.rate_limiter import check_rate_limit
from app.services.security_logging import log_api_key_usage

router = APIRouter(prefix="/mcp", tags=["mcp"])


def _mcp_headers() -> dict:
    return {
        "MCP-Protocol-Version": DEFAULT_PROTOCOL_VERSION,
        "Cache-Control": "no-store",
    }


@router.get("")
async def mcp_info(
    api_key=Depends(require_read_scope),
    request: Request = None,
):
    """Discover MCP tools (same auth as POST /mcp)."""
    log_api_key_usage(str(api_key.id), str(api_key.tenant_id), "/mcp", request)
    if not check_rate_limit(request, api_key):
        raise ErrorCodeException(
            status_code=429, error_code=ErrorCode.RATE_LIMIT_EXCEEDED
        )
    return {
        "name": SERVER_NAME,
        "version": SERVER_VERSION,
        "transport": "streamable-http",
        "protocolVersion": DEFAULT_PROTOCOL_VERSION,
        "authentication": "X-API-Key or Authorization: Bearer",
        "tools": [tool["name"] for tool in TOOLS],
        "readonly": True,
    }


@router.post("")
async def mcp_jsonrpc(
    request: Request,
    api_key=Depends(require_read_scope),
    db: Session = Depends(get_db),
):
    """JSON-RPC MCP (initialize, tools/list, tools/call, ping). Read-only."""
    try:
        payload = await request.json()
    except Exception:
        raise ErrorCodeException(
            status_code=400, error_code=ErrorCode.INVALID_FILE_FORMAT, detail="Invalid JSON body"
        )
    tool_name = None
    if isinstance(payload, dict):
        params = payload.get("params") or {}
        tool_name = params.get("name")
    endpoint = f"/mcp/{tool_name}" if tool_name else "/mcp"
    log_api_key_usage(str(api_key.id), str(api_key.tenant_id), endpoint, request)
    if not check_rate_limit(request, api_key):
        raise ErrorCodeException(
            status_code=429, error_code=ErrorCode.RATE_LIMIT_EXCEEDED
        )

    body, status_code = handle_mcp_payload(payload, db, api_key.tenant_id)
    if body is None:
        return Response(status_code=status_code, headers=_mcp_headers())
    return JSONResponse(content=body, status_code=status_code, headers=_mcp_headers())
