"""MCP JSON-RPC (tools only) for Industrace External API keys."""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.services.mcp_inventory import (
    InventoryError,
    get_asset_context,
    get_impact,
    get_zone_compliance,
    list_asset_vulnerabilities,
    list_discovered_devices,
    list_high_risk,
    search_inventory,
    tenant_overview,
)

logger = logging.getLogger(__name__)

PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "industrace"
SERVER_VERSION = "2.3.4"
INSTRUCTIONS = (
    "Industrace is an industrial CMDB (assets, risk, CVE associations, "
    "IEC 62443 assessment, network discovery). It is not a process-control "
    "system and does not certify IEC 62443 compliance. Prefer search_inventory "
    "then get_asset_context. Keep answers grounded in tool results."
)
MAX_MCP_BATCH = 8

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "search_inventory",
        "description": (
            "Search the tenant inventory (assets, sites, locations, areas, "
            "contacts, manufacturers, suppliers, security zones, linked CVEs)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "Search text"},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 8,
                },
            },
            "required": ["q"],
        },
    },
    {
        "name": "get_asset_context",
        "description": (
            "One-shot asset dossier: identity, Purdue, risk, interfaces, "
            "zone membership, top vulnerabilities, review dates."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_id": {"type": "string", "description": "Asset UUID"},
            },
            "required": ["asset_id"],
        },
    },
    {
        "name": "list_high_risk",
        "description": "List assets with risk_score >= 7 (optional site filter).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 10,
                },
                "site_id": {"type": "string", "description": "Optional site UUID"},
            },
        },
    },
    {
        "name": "list_asset_vulnerabilities",
        "description": "CVE associations for one asset, with review status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_id": {"type": "string"},
                "status": {
                    "type": "string",
                    "description": (
                        "Optional filter: unreviewed, acknowledged, "
                        "not_applicable, mitigated, patched"
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 20,
                },
            },
            "required": ["asset_id"],
        },
    },
    {
        "name": "get_zone_compliance",
        "description": (
            "IEC 62443 gap analysis for a security zone (SL-T vs SL-A). "
            "Returns FEATURE_DISABLED if the module is off. Not a certification."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"zone_id": {"type": "string"}},
            "required": ["zone_id"],
        },
    },
    {
        "name": "list_discovered_devices",
        "description": (
            "Devices seen by network probes that are not yet imported as assets "
            "(discovered / matched / conflict by default)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "probe_id": {"type": "string"},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 20,
                },
            },
        },
    },
    {
        "name": "get_impact",
        "description": (
            "What else is affected if this asset fails (dependency / risk "
            "propagation). Assessment only, not a live OT command."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_id": {"type": "string"},
                "max_depth": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "default": 4,
                },
            },
            "required": ["asset_id"],
        },
    },
    {
        "name": "tenant_overview",
        "description": (
            "Compact tenant snapshot: asset counts, high-risk, overdue reviews, "
            "unreviewed CVEs, open discovered devices, probe health."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _jsonrpc_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _jsonrpc_result(req_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _tool_text(payload: Any, is_error: bool = False) -> Dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def _call_tool(
    name: str,
    arguments: Dict[str, Any],
    db: Session,
    tenant_id: uuid.UUID,
) -> Dict[str, Any]:
    args = arguments or {}
    if name == "search_inventory":
        q = (args.get("q") or "").strip()
        if not q:
            raise InventoryError("INVALID_INPUT", "q is required", http_status=400)
        return search_inventory(db, tenant_id, q, args.get("limit", 8))
    if name == "get_asset_context":
        return get_asset_context(db, tenant_id, args.get("asset_id"))
    if name == "list_high_risk":
        return list_high_risk(
            db, tenant_id, args.get("limit", 10), args.get("site_id")
        )
    if name == "list_asset_vulnerabilities":
        return list_asset_vulnerabilities(
            db,
            tenant_id,
            args.get("asset_id"),
            status=args.get("status"),
            limit=args.get("limit", 20),
        )
    if name == "get_zone_compliance":
        return get_zone_compliance(db, tenant_id, args.get("zone_id"))
    if name == "list_discovered_devices":
        return list_discovered_devices(
            db,
            tenant_id,
            status=args.get("status"),
            probe_id=args.get("probe_id"),
            limit=args.get("limit", 20),
        )
    if name == "get_impact":
        return get_impact(
            db, tenant_id, args.get("asset_id"), args.get("max_depth", 4)
        )
    if name == "tenant_overview":
        return tenant_overview(db, tenant_id)
    raise InventoryError("INVALID_INPUT", f"Unknown tool: {name}", http_status=400)


def handle_mcp_request(
    message: Dict[str, Any],
    db: Session,
    tenant_id: uuid.UUID,
) -> Tuple[Optional[Dict[str, Any]], int]:
    """
    Handle one JSON-RPC message.
    Returns (body or None, http_status). None body means 202 for notifications.
    """
    if not isinstance(message, dict) or message.get("jsonrpc") not in (None, "2.0"):
        return _jsonrpc_error(None, -32600, "Invalid Request"), 400

    method = message.get("method")
    req_id = message.get("id")
    params = message.get("params") or {}
    is_notification = "id" not in message

    if method == "initialize":
        requested = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
        version = (
            requested if requested in PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        )
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": INSTRUCTIONS,
        }
        return _jsonrpc_result(req_id, result), 200

    if method in ("notifications/initialized", "notifications/cancelled"):
        return None, 202

    if is_notification:
        return None, 202

    if method == "ping":
        return _jsonrpc_result(req_id, {}), 200

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": TOOLS}), 200

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not name:
            return _jsonrpc_error(req_id, -32602, "Missing tool name"), 400
        try:
            payload = _call_tool(name, arguments, db, tenant_id)
            return _jsonrpc_result(req_id, _tool_text(payload, is_error=False)), 200
        except InventoryError as exc:
            err_payload = {"error": exc.code, "message": exc.message}
            return _jsonrpc_result(req_id, _tool_text(err_payload, is_error=True)), 200
        except Exception:
            logger.exception("MCP tools/call failed for tool %s", name)
            err_payload = {"error": "INTERNAL_ERROR", "message": "Internal error"}
            return _jsonrpc_result(req_id, _tool_text(err_payload, is_error=True)), 200

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}"), 200


def handle_mcp_payload(
    payload: Any,
    db: Session,
    tenant_id: uuid.UUID,
) -> Tuple[Any, int]:
    if isinstance(payload, list):
        if len(payload) > MAX_MCP_BATCH:
            return (
                _jsonrpc_error(None, -32600, f"Batch limited to {MAX_MCP_BATCH} messages"),
                400,
            )
        bodies = []
        status = 200
        for item in payload:
            body, item_status = handle_mcp_request(item, db, tenant_id)
            if body is not None:
                bodies.append(body)
            if item_status >= 400:
                status = item_status
        return bodies, status
    return handle_mcp_request(payload, db, tenant_id)
