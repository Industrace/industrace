"""Regression tests for tenant list/create isolation."""
import uuid
from datetime import datetime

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
from app.routers import tenants
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS, EDITOR_DEFAULT_PERMISSIONS


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def tenants_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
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


def _tenant_user(db, permissions, name):
    tenant = Tenant(id=uuid.uuid4(), name=name, slug=f"t-{uuid.uuid4().hex[:8]}")
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="role",
        permissions=permissions,
        is_active=True,
    )
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"user-{uuid.uuid4().hex[:8]}@test.com",
        password_hash="hash",
        name="User",
        role_id=role.id,
        is_active=True,
    )
    db.add_all([tenant, role, user])
    db.commit()
    db.refresh(user)
    user.role = role
    return tenant, user


def _client(db, user):
    app = FastAPI()
    app.include_router(tenants.router)

    def override_db():
        yield db

    def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def test_editor_lists_only_current_tenant(tenants_db):
    tenant_a, editor = _tenant_user(tenants_db, EDITOR_DEFAULT_PERMISSIONS, "A")
    tenant_b, _ = _tenant_user(tenants_db, EDITOR_DEFAULT_PERMISSIONS, "B")
    client = _client(tenants_db, editor)

    response = client.get("/tenants")
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert ids == {str(tenant_a.id)}
    assert str(tenant_b.id) not in ids


def test_tenant_admin_cannot_create_tenant(tenants_db):
    tenant, admin = _tenant_user(tenants_db, ADMIN_DEFAULT_PERMISSIONS, "A")
    client = _client(tenants_db, admin)

    response = client.post(
        "/tenants",
        json={
            "id": str(uuid.uuid4()),
            "name": "Hijacked",
            "slug": f"hijack-{uuid.uuid4().hex[:8]}",
            "created_at": datetime.utcnow().isoformat(),
        },
    )
    assert response.status_code == 403
    assert tenants_db.query(Tenant).count() == 1
    assert tenants_db.query(Tenant).filter(Tenant.id == tenant.id).one().name == "A"
