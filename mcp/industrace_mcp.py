"""Stdio MCP proxy: forwards JSON-RPC to an Industrace POST /mcp endpoint.

No third-party deps (stdlib only). Cursor / Claude Desktop speak newline-delimited
JSON on stdio; this process must not write anything else to stdout.
"""
from __future__ import annotations

import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from typing import Any, Optional, Tuple

DEFAULT_URL = "http://localhost:8000"


def mcp_url() -> str:
    return os.environ.get("INDUSTRACE_URL", DEFAULT_URL).rstrip("/") + "/mcp"


def api_key() -> str:
    key = os.environ.get("INDUSTRACE_API_KEY", "").strip()
    if not key:
        raise SystemExit(
            "INDUSTRACE_API_KEY is required (tenant External API key, prefix ind_)"
        )
    return key


def verify_tls() -> bool:
    return os.environ.get("INDUSTRACE_TLS_VERIFY", "true").lower() != "false"


def ssl_context() -> Optional[ssl.SSLContext]:
    if verify_tls():
        return None
    return ssl._create_unverified_context()


def read_stdio_message() -> Optional[Any]:
    """One MCP stdio message: a single JSON line (not LSP Content-Length)."""
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        stripped = line.strip()
        if not stripped:
            continue
        return json.loads(stripped.decode("utf-8"))


def write_stdio_message(payload: Any, out: Optional[Any] = None) -> None:
    stream = out if out is not None else sys.stdout.buffer
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    stream.write(body.encode("utf-8") + b"\n")
    stream.flush()


def forward(message: Any) -> Tuple[Optional[Any], int]:
    data = json.dumps(message).encode("utf-8")
    request = urllib.request.Request(
        mcp_url(),
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-API-Key": api_key(),
        },
    )
    try:
        with urllib.request.urlopen(
            request, timeout=60, context=ssl_context()
        ) as response:
            raw = response.read()
            status = getattr(response, "status", 200)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    if status == 202 or not raw:
        return None, status
    return json.loads(raw.decode("utf-8")), status


def run() -> None:
    while True:
        message = read_stdio_message()
        if message is None:
            break
        try:
            body, _status = forward(message)
        except Exception as exc:
            req_id = message.get("id") if isinstance(message, dict) else None
            write_stdio_message(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32000,
                        "message": f"Industrace MCP HTTP error: {exc}",
                    },
                }
            )
            continue
        if body is None:
            continue
        if isinstance(body, list):
            for item in body:
                write_stdio_message(item)
        else:
            write_stdio_message(body)


if __name__ == "__main__":
    run()
