import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.api_key import (
    ApiKeyCreate,
    ApiKeyRead,
    ApiKeyUpdate,
    _parse_scopes,
)


def test_parse_scopes_from_json_string():
    assert _parse_scopes('["read"]') == ["read"]
    assert _parse_scopes('["read", "write"]') == ["read", "write"]


def test_parse_scopes_from_list():
    assert _parse_scopes(["read"]) == ["read"]


def test_api_key_read_accepts_db_json_scopes():
    payload = {
        "id": uuid.uuid4(),
        "tenant_id": uuid.uuid4(),
        "created_by": uuid.uuid4(),
        "name": "MCP live test",
        "scopes": '["read"]',
        "rate_limit": "100/hour",
        "is_active": True,
        "last_used_at": None,
        "expires_at": None,
        "created_at": datetime.now(timezone.utc),
    }
    key = ApiKeyRead.model_validate(payload)
    assert key.scopes == ["read"]


def test_api_key_create_accepts_allowed_scopes():
    key = ApiKeyCreate(name="ok", scopes=["read", "write", "admin"])
    assert key.scopes == ["read", "write", "admin"]


def test_api_key_create_rejects_unknown_scopes():
    with pytest.raises(ValidationError) as exc:
        ApiKeyCreate(name="bad", scopes=["read", "superuser"])
    assert "Invalid API key scopes" in str(exc.value)


def test_api_key_update_rejects_unknown_scopes():
    with pytest.raises(ValidationError) as exc:
        ApiKeyUpdate(scopes=["admin", "root"])
    assert "Invalid API key scopes" in str(exc.value)


def test_api_key_create_expands_write_to_include_read():
    key = ApiKeyCreate(name="writer", scopes=["write"])
    assert key.scopes == ["read", "write"]


def test_api_key_create_rejects_empty_scopes():
    with pytest.raises(ValidationError):
        ApiKeyCreate(name="empty", scopes=[])


def test_api_key_read_keeps_legacy_scopes():
    payload = {
        "id": uuid.uuid4(),
        "tenant_id": uuid.uuid4(),
        "created_by": uuid.uuid4(),
        "name": "legacy",
        "scopes": '["read", "assets"]',
        "rate_limit": "100/hour",
        "is_active": True,
        "last_used_at": None,
        "expires_at": None,
        "created_at": datetime.now(timezone.utc),
    }
    key = ApiKeyRead.model_validate(payload)
    assert key.scopes == ["read", "assets"]
