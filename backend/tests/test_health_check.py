"""Tests for deep health checks (database, Redis)."""

from contextlib import contextmanager
from unittest.mock import MagicMock

from sqlalchemy.exc import OperationalError

from app.services import health_check as health


def test_check_database_ok():
    result = health.check_database()
    assert result["status"] == "ok"
    assert "latency_ms" in result
    assert "detail" not in result


def test_check_database_error(monkeypatch):
    @contextmanager
    def _failing_connect():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        yield  # pragma: no cover

    fake_engine = MagicMock()
    fake_engine.connect = _failing_connect
    monkeypatch.setattr(health, "engine", fake_engine)

    result = health.check_database()
    assert result["status"] == "error"
    assert "detail" not in result
    assert "connection refused" not in str(result)


def test_check_redis_disabled(monkeypatch):
    monkeypatch.setattr(health.settings, "REDIS_ENABLED", False)
    result = health.check_redis()
    assert result["status"] == "disabled"
    assert "detail" not in result


def test_check_redis_unavailable(monkeypatch):
    monkeypatch.setattr(health.settings, "REDIS_ENABLED", True)
    monkeypatch.setattr(health.settings, "REDIS_URL", "redis://127.0.0.1:6399/0")

    result = health.check_redis()
    assert result["status"] == "unavailable"
    assert "detail" not in result


def test_build_health_payload_healthy(monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: {"status": "ok", "latency_ms": 1.0})
    monkeypatch.setattr(
        health,
        "check_redis",
        lambda: {"status": "disabled"},
    )
    monkeypatch.setattr(health.settings, "REDIS_ENABLED", False)

    payload, status_code = health.build_health_payload()
    assert status_code == 200
    assert payload["status"] == "healthy"
    assert "environment" not in payload
    assert "checks" not in payload
    assert "version" not in payload


def test_build_health_payload_degraded(monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: {"status": "ok", "latency_ms": 1.0})
    monkeypatch.setattr(
        health,
        "check_redis",
        lambda: {"status": "unavailable"},
    )
    monkeypatch.setattr(health.settings, "REDIS_ENABLED", True)

    payload, status_code = health.build_health_payload()
    assert status_code == 200
    assert payload["status"] == "degraded"
    assert "checks" not in payload


def test_build_health_payload_unhealthy(monkeypatch):
    monkeypatch.setattr(
        health,
        "check_database",
        lambda: {"status": "error"},
    )
    monkeypatch.setattr(health, "check_redis", lambda: {"status": "disabled"})

    payload, status_code = health.build_health_payload()
    assert status_code == 503
    assert payload["status"] == "unhealthy"
    assert "detail" not in payload
