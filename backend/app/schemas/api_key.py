# backend/schemas/api_key.py
from pydantic import BaseModel, Field, ConfigDict, field_validator
from typing import Optional, List, Any
from datetime import datetime
import json
import uuid

ALLOWED_API_KEY_SCOPES = frozenset({"read", "write", "admin"})


def _parse_scopes(value: Any) -> List[str]:
    if value is None:
        return ["read"]
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        except json.JSONDecodeError:
            pass
        return [value] if value else ["read"]
    return ["read"]


def _validate_allowed_scopes(scopes: List[str]) -> List[str]:
    invalid = sorted({scope for scope in scopes if scope not in ALLOWED_API_KEY_SCOPES})
    if invalid:
        raise ValueError(
            "Invalid API key scopes: "
            + ", ".join(invalid)
            + f". Allowed: {', '.join(sorted(ALLOWED_API_KEY_SCOPES))}"
        )
    return scopes


def _normalize_scopes(scopes: List[str]) -> List[str]:
    _validate_allowed_scopes(scopes)
    if not scopes:
        raise ValueError("At least one API key scope is required")
    selected = set(scopes)
    if "admin" in selected:
        selected.update({"read", "write"})
    elif "write" in selected:
        selected.add("read")
    return [scope for scope in ("read", "write", "admin") if scope in selected]


class ApiKeyBase(BaseModel):
    name: str = Field(..., description="API Key name")
    scopes: List[str] = Field(default=["read"], description="API Key scopes")
    rate_limit: str = Field(
        default="100/hour", description="Rate limit for the API Key"
    )
    expires_at: Optional[datetime] = Field(
        None, description="API Key expiration date"
    )

    @field_validator("scopes", mode="before")
    @classmethod
    def coerce_scopes(cls, value: Any) -> List[str]:
        return _parse_scopes(value)


class ApiKeyCreate(ApiKeyBase):
    @field_validator("scopes")
    @classmethod
    def allowlist_scopes(cls, value: List[str]) -> List[str]:
        return _normalize_scopes(value)


class ApiKeyUpdate(BaseModel):
    name: Optional[str] = None
    scopes: Optional[List[str]] = None
    rate_limit: Optional[str] = None
    expires_at: Optional[datetime] = None
    is_active: Optional[bool] = None

    @field_validator("scopes", mode="before")
    @classmethod
    def coerce_scopes(cls, value: Any) -> Any:
        if value is None:
            return value
        return _parse_scopes(value)

    @field_validator("scopes")
    @classmethod
    def allowlist_scopes(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return value
        return _normalize_scopes(value)


class ApiKeyRead(ApiKeyBase):
    id: uuid.UUID
    tenant_id: uuid.UUID
    is_active: bool
    last_used_at: Optional[datetime]
    created_at: datetime
    created_by: uuid.UUID

    model_config = ConfigDict(from_attributes=True)


class ApiKeyResponse(BaseModel):
    id: uuid.UUID
    name: str
    key: str  
    scopes: List[str]
    rate_limit: str
    expires_at: Optional[datetime]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ApiKeyUsage(BaseModel):
    api_key_id: uuid.UUID
    endpoint: str
    method: str
    ip_address: str
    user_agent: Optional[str]
    response_time: float
    status_code: int
    timestamp: datetime
