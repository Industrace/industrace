"""Regression tests for SSO default role and auth-methods tenant isolation."""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import Role, Tenant, User
from app.models.audit_log import AuditLog
from app.models.tenant_sso_config import TenantSSOConfig
from app.routers import sso
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS, EDITOR_DEFAULT_PERMISSIONS
from app.services.sso_auth import SSOAuthService
from app.services.sso_encryption import encrypt_secret


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def sso_db(monkeypatch):
    from cryptography.fernet import Fernet
    import app.services.sso_encryption as sso_encryption
    from app.config import settings

    key = Fernet.generate_key().decode()
    monkeypatch.setenv("ENCRYPTION_KEY", key)
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", key)
    monkeypatch.setattr(sso_encryption, "_fernet", None)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        TenantSSOConfig.__table__,
        AuditLog.__table__,
    ]
    _sqlite_jsonb_compat(tables)
    Base.metadata.create_all(bind=engine, tables=tables)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def _role(db, tenant_id, name, permissions):
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        name=name,
        permissions=permissions,
        is_active=True,
    )
    db.add(role)
    db.commit()
    db.refresh(role)
    return role


def _user(db, tenant_id, role, email, **kwargs):
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        email=email,
        password_hash=kwargs.get("password_hash", "hash"),
        name=email.split("@")[0],
        role_id=role.id,
        is_active=True,
        auth_provider=kwargs.get("auth_provider", "local"),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    user.role = role
    return user


def _client(db, user):
    app = FastAPI()
    app.include_router(sso.router)

    def override_db():
        yield db

    def override_user():
        db.refresh(user)
        if user.role_id:
            user.role = db.query(Role).filter(Role.id == user.role_id).first()
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def _setup(db):
    tenant_a = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
    tenant_b = Tenant(id=uuid.uuid4(), name="B", slug=f"b-{uuid.uuid4().hex[:8]}")
    db.add_all([tenant_a, tenant_b])
    db.commit()

    admin_role = _role(db, tenant_a.id, "admin", ADMIN_DEFAULT_PERMISSIONS)
    writer_perms = dict(ADMIN_DEFAULT_PERMISSIONS)
    writer_perms["users"] = 2
    writer_perms["sso"] = 2
    writer_role = _role(db, tenant_a.id, "sso-writer", writer_perms)
    viewer_role = _role(db, tenant_a.id, "viewer", EDITOR_DEFAULT_PERMISSIONS)
    foreign_admin = _role(db, tenant_b.id, "admin", ADMIN_DEFAULT_PERMISSIONS)

    admin = _user(db, tenant_a.id, admin_role, f"admin-{uuid.uuid4().hex[:8]}@test.com")
    writer = _user(db, tenant_a.id, writer_role, f"writer-{uuid.uuid4().hex[:8]}@test.com")
    foreign_user = _user(
        db, tenant_b.id, foreign_admin, f"foreign-{uuid.uuid4().hex[:8]}@test.com"
    )
    return {
        "tenant_a": tenant_a,
        "tenant_b": tenant_b,
        "admin_role": admin_role,
        "writer_role": writer_role,
        "viewer_role": viewer_role,
        "foreign_admin": foreign_admin,
        "admin": admin,
        "writer": writer,
        "foreign_user": foreign_user,
    }


def _sso_payload(default_role_id=None):
    payload = {
        "provider_type": "azure_ad",
        "enabled": False,
        "client_id": "client",
        "client_secret": "secret",
        "auto_provision_enabled": True,
        "domain_restriction": "test.com",
    }
    if default_role_id is not None:
        payload["default_role_id"] = str(default_role_id)
    return payload


def test_sso_config_rejects_foreign_or_escalating_default_role(sso_db):
    ctx = _setup(sso_db)
    writer_client = _client(sso_db, ctx["writer"])

    foreign = writer_client.post(
        "/auth/sso/config", json=_sso_payload(ctx["foreign_admin"].id)
    )
    assert foreign.status_code == 404

    escalating = writer_client.post(
        "/auth/sso/config", json=_sso_payload(ctx["admin_role"].id)
    )
    assert escalating.status_code == 403

    allowed = writer_client.post(
        "/auth/sso/config", json=_sso_payload(ctx["viewer_role"].id)
    )
    assert allowed.status_code == 201
    assert allowed.json()["default_role_id"] == str(ctx["viewer_role"].id)


def test_auth_methods_are_tenant_scoped(sso_db):
    ctx = _setup(sso_db)
    client = _client(sso_db, ctx["admin"])

    own = client.get(f"/auth/sso/users/{ctx['admin'].id}/auth-methods")
    assert own.status_code == 200

    foreign = client.get(f"/auth/sso/users/{ctx['foreign_user'].id}/auth-methods")
    assert foreign.status_code == 404


def test_auto_provision_falls_back_to_same_tenant_viewer(sso_db):
    ctx = _setup(sso_db)
    config = TenantSSOConfig(
        tenant_id=ctx["tenant_a"].id,
        provider_type="azure_ad",
        enabled=True,
        client_id="client",
        client_secret_encrypted=encrypt_secret("secret"),
        auto_provision_enabled=True,
        domain_restriction="example.com",
        default_role_id=ctx["foreign_admin"].id,
    )
    sso_db.add(config)
    sso_db.commit()

    user = SSOAuthService.find_or_create_user(
        sso_db,
        {
            "id": "ext-1",
            "mail": "new-user@example.com",
            "displayName": "New User",
            "userPrincipalName": "new-user@example.com",
        },
        ctx["tenant_a"].id,
        config,
    )
    assert user.tenant_id == ctx["tenant_a"].id
    assert user.role_id == ctx["viewer_role"].id
