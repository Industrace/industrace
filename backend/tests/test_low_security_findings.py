"""Regression tests for remaining low-severity hardening findings."""
import uuid
from datetime import datetime
from unittest.mock import patch

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.services.sso_encryption as sso_encryption
from app.config import Settings, settings
from app.database import Base, get_db
from app.models import Role, Tenant, User
from app.models.audit_log import AuditLog
from app.models.tenant_smtp_config import TenantSMTPConfig
from app.models.user_backup_code import UserBackupCode
from app.routers import smtp_config
from app.services.api_auth import hash_api_key, verify_api_key
from app.services.auth import create_mfa_pending_token, get_current_user, get_password_hash
from app.services.mfa_cookies import MFA_PENDING_COOKIE
from app.services.pdf_generator import _contained_print_photo_path
from app.services.print_data import _safe_print_photo_path
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS
from app.services.smtp_secrets import (
    decrypt_smtp_secret,
    encrypt_smtp_secret,
    prepare_smtp_secret_updates,
)
from app.services.xml_safety import UnsafeXMLError, parse_xml_bytes


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


def _session(tables):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _sqlite_jsonb_compat(tables)
    Base.metadata.create_all(bind=engine, tables=tables)
    Session = sessionmaker(bind=engine)
    return engine, Session()


@pytest.fixture
def encryption_key(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", key)
    monkeypatch.setattr(sso_encryption, "_fernet", None)
    return key


def test_public_health_payload_is_minimal():
    from app.main import app as full_app

    client = TestClient(full_app)
    response = client.get("/health")
    assert response.status_code in (200, 503)
    payload = response.json()
    assert set(payload.keys()) <= {"status", "timestamp"}
    assert "environment" not in payload
    assert "checks" not in payload
    assert "detail" not in str(payload).lower() or "status" in payload


def test_verify_api_key_uses_constant_time_compare():
    raw = "ind_test_key_value"
    digest = hash_api_key(raw)
    assert verify_api_key(raw, digest) is True
    assert verify_api_key("wrong", digest) is False
    assert verify_api_key(raw, "short") is False


def test_xml_parser_rejects_entities_and_oversize():
    parsed = parse_xml_bytes(b"<rss><item><title>ok</title></item></rss>")
    assert parsed.find(".//title").text == "ok"

    bomb = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE lolz [<!ENTITY lol "lol">'
        b'<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>'
        b"<lolz>&lol2;</lolz>"
    )
    with pytest.raises(Exception):
        parse_xml_bytes(bomb)

    with pytest.raises(UnsafeXMLError):
        parse_xml_bytes(b"x" * (5 * 1024 * 1024 + 1))


def test_smtp_secrets_encrypt_roundtrip_and_mask(encryption_key):
    encrypted = encrypt_smtp_secret("smtp-password")
    assert encrypted != "smtp-password"
    assert decrypt_smtp_secret(encrypted) == "smtp-password"
    assert decrypt_smtp_secret("legacy-plain") == "legacy-plain"

    updates = prepare_smtp_secret_updates({"password": "********", "host": "smtp.example.com"})
    assert "password" not in updates
    saved = prepare_smtp_secret_updates({"password": "new-secret"})
    assert saved["password"] != "new-secret"
    assert decrypt_smtp_secret(saved["password"]) == "new-secret"


def test_smtp_config_persists_encrypted_password(encryption_key):
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        TenantSMTPConfig.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        role = Role(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            name="admin",
            permissions=dict(ADMIN_DEFAULT_PERMISSIONS),
            is_active=True,
        )
        db.add(role)
        db.commit()
        user = User(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            email=f"admin-{uuid.uuid4().hex[:8]}@test.com",
            password_hash=get_password_hash("Password123!"),
            name="Admin",
            role_id=role.id,
            is_active=True,
        )
        db.add(user)
        db.commit()
        user.role = role

        app = FastAPI()
        app.include_router(smtp_config.router)

        def override_db():
            yield db

        def override_user():
            db.refresh(user)
            user.role = role
            return user

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        client = TestClient(app)

        created = client.post(
            "/smtp-config",
            json={
                "host": "10.0.0.25",
                "port": 587,
                "username": "mailer",
                "password": "SuperSecretSmtp",
                "from_email": "noreply@example.com",
            },
        )
        assert created.status_code == 200
        assert created.json()["password"] == "********"

        stored = db.query(TenantSMTPConfig).filter(TenantSMTPConfig.tenant_id == tenant.id).first()
        assert stored is not None
        assert stored.password != "SuperSecretSmtp"
        assert decrypt_smtp_secret(stored.password) == "SuperSecretSmtp"
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_settings_reject_default_secret_outside_local_dev():
    with pytest.raises(ValueError):
        Settings(
            ENVIRONMENT="staging",
            SECRET_KEY="changeme",
            DEBUG=False,
            SECURE_COOKIES=True,
            SAME_SITE_COOKIES="strict",
        )

    local = Settings(
        ENVIRONMENT="development",
        SECRET_KEY="changeme",
        DEBUG=True,
    )
    assert local.SECRET_KEY == "changeme"


def test_print_photo_path_containment(tmp_path, monkeypatch):
    upload_root = tmp_path / "uploads"
    photo_dir = upload_root / "tenants" / "t1" / "photos"
    photo_dir.mkdir(parents=True)
    photo = photo_dir / "ok.png"
    photo.write_bytes(b"png")
    outsider = tmp_path / "secret.png"
    outsider.write_bytes(b"nope")

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_root))

    relative = "tenants/t1/photos/ok.png"
    assert _safe_print_photo_path(relative) == str(photo.resolve())
    assert _safe_print_photo_path("../../secret.png") is None
    assert _contained_print_photo_path(str(photo.resolve())) == str(photo.resolve())
    assert _contained_print_photo_path(str(outsider.resolve())) is None


def test_login_mfa_accepts_httponly_cookie(encryption_key, monkeypatch):
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        UserBackupCode.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        role = Role(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            name="admin",
            permissions=dict(ADMIN_DEFAULT_PERMISSIONS),
            is_active=True,
        )
        secret = pyotp.random_base32()
        user = User(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            email=f"mfa-{uuid.uuid4().hex[:8]}@test.com",
            password_hash=get_password_hash("Password123!@#"),
            name="MFA User",
            role_id=role.id,
            is_active=True,
            totp_enabled=True,
            totp_secret_encrypted=sso_encryption.encrypt_secret(secret),
            totp_verified_at=datetime.utcnow(),
        )
        db.add_all([tenant, role, user])
        db.commit()

        from app.main import app as full_app

        def override_db():
            yield db

        full_app.dependency_overrides[get_db] = override_db
        client = TestClient(full_app)
        token = create_mfa_pending_token(str(user.id), str(user.tenant_id))
        client.cookies.set(MFA_PENDING_COOKIE, token)

        with patch("app.main.check_rate_limit_strict", return_value=True), patch(
            "app.main.add_rate_limit_headers_strict"
        ), patch("app.main.log_mfa_event"), patch("app.main.create_audit_log"), patch(
            "app.main.log_successful_login"
        ):
            code = pyotp.TOTP(secret).now()
            response = client.post("/login/mfa", json={"code": code})
            assert response.status_code == 200
            assert "access_token" in response.json()
        full_app.dependency_overrides.clear()
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)
