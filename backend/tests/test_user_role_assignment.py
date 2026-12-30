"""Regression tests for role assignment privilege checks."""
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
from app.routers import users
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS, EDITOR_DEFAULT_PERMISSIONS


STRONG_PASSWORD = "GoodPassword1!"


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def users_db():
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


def _user(db, tenant_id, role, email):
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        email=email,
        password_hash="hash",
        name=email.split("@")[0],
        role_id=role.id,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    user.role = role
    return user


def _client(db, user):
    app = FastAPI()
    app.include_router(users.router)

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


def _setup_tenants(db):
    tenant_a = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
    tenant_b = Tenant(id=uuid.uuid4(), name="B", slug=f"b-{uuid.uuid4().hex[:8]}")
    db.add_all([tenant_a, tenant_b])
    db.commit()

    admin_role = _role(db, tenant_a.id, "admin", ADMIN_DEFAULT_PERMISSIONS)
    custom_perms = dict(EDITOR_DEFAULT_PERMISSIONS)
    custom_perms["users"] = 2
    writer_role = _role(db, tenant_a.id, "user-writer", custom_perms)
    editor_role = _role(db, tenant_a.id, "editor", EDITOR_DEFAULT_PERMISSIONS)
    foreign_admin = _role(db, tenant_b.id, "admin", ADMIN_DEFAULT_PERMISSIONS)

    writer = _user(db, tenant_a.id, writer_role, f"writer-{uuid.uuid4().hex[:8]}@test.com")
    admin = _user(db, tenant_a.id, admin_role, f"admin-{uuid.uuid4().hex[:8]}@test.com")
    peer = _user(db, tenant_a.id, editor_role, f"peer-{uuid.uuid4().hex[:8]}@test.com")
    return {
        "tenant_a": tenant_a,
        "admin_role": admin_role,
        "writer_role": writer_role,
        "editor_role": editor_role,
        "foreign_admin": foreign_admin,
        "writer": writer,
        "admin": admin,
        "peer": peer,
    }


def test_user_writer_cannot_assign_admin_role(users_db):
    ctx = _setup_tenants(users_db)
    client = _client(users_db, ctx["writer"])

    created = client.post(
        "/users",
        json={
            "name": "New User",
            "email": f"new-{uuid.uuid4().hex[:8]}@test.com",
            "password": STRONG_PASSWORD,
            "role_id": str(ctx["admin_role"].id),
        },
    )
    assert created.status_code == 403

    updated = client.put(
        f"/users/{ctx['peer'].id}",
        json={"role_id": str(ctx["admin_role"].id)},
    )
    assert updated.status_code == 403
    users_db.refresh(ctx["peer"])
    assert ctx["peer"].role_id == ctx["editor_role"].id


def test_user_writer_cannot_change_own_role(users_db):
    ctx = _setup_tenants(users_db)
    client = _client(users_db, ctx["writer"])

    response = client.put(
        f"/users/{ctx['writer'].id}",
        json={"role_id": str(ctx["editor_role"].id)},
    )
    assert response.status_code == 403
    users_db.refresh(ctx["writer"])
    assert ctx["writer"].role_id == ctx["writer_role"].id


def test_cannot_assign_another_tenant_role(users_db):
    ctx = _setup_tenants(users_db)
    client = _client(users_db, ctx["admin"])

    created = client.post(
        "/users",
        json={
            "name": "New User",
            "email": f"new-{uuid.uuid4().hex[:8]}@test.com",
            "password": STRONG_PASSWORD,
            "role_id": str(ctx["foreign_admin"].id),
        },
    )
    assert created.status_code == 404

    updated = client.put(
        f"/users/{ctx['peer'].id}",
        json={"role_id": str(ctx["foreign_admin"].id)},
    )
    assert updated.status_code == 404
    users_db.refresh(ctx["peer"])
    assert ctx["peer"].role_id == ctx["editor_role"].id


def test_admin_can_assign_editor_role(users_db):
    ctx = _setup_tenants(users_db)
    client = _client(users_db, ctx["admin"])
    email = f"created-{uuid.uuid4().hex[:8]}@test.com"

    created = client.post(
        "/users",
        json={
            "name": "Created Editor",
            "email": email,
            "password": STRONG_PASSWORD,
            "role_id": str(ctx["editor_role"].id),
        },
    )
    assert created.status_code == 200
    assert created.json()["role_id"] == str(ctx["editor_role"].id)

    updated = client.put(
        f"/users/{ctx['peer'].id}",
        json={"role_id": str(ctx["writer_role"].id)},
    )
    assert updated.status_code == 200
    users_db.refresh(ctx["peer"])
    assert ctx["peer"].role_id == ctx["writer_role"].id
