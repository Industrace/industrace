"""Tests for probe API key resolution."""
import pytest
from fastapi import HTTPException

from app.services.probe_auth import resolve_probe_api_key


def test_resolve_probe_api_key_accepts_header():
    assert resolve_probe_api_key("header-key") == "header-key"


def test_resolve_probe_api_key_rejects_missing_header():
    with pytest.raises(HTTPException) as exc:
        resolve_probe_api_key(None)
    assert exc.value.status_code == 401


def test_resolve_probe_api_key_rejects_blank_header():
    with pytest.raises(HTTPException) as exc:
        resolve_probe_api_key("   ")
    assert exc.value.status_code == 401
