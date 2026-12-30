"""Regression tests for role create/update privilege ceilings."""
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
from app.routers import roles
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS, EDITOR_DEFAULT_PERMISSIONS


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def roles_db():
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


def _role(db, tenant_id, name, permissions, parent_role_id=None):
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        name=name,
        permissions=permissions,
        parent_role_id=parent_role_id,
        is_active=True,
        is_inheritable=True,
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
    app.include_router(roles.router)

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
    writer_perms = dict(EDITOR_DEFAULT_PERMISSIONS)
    writer_perms["roles"] = 2
    writer_role = _role(db, tenant_a.id, "role-writer", writer_perms)
    editor_role = _role(db, tenant_a.id, "editor", EDITOR_DEFAULT_PERMISSIONS)
    foreign_admin = _role(db, tenant_b.id, "admin", ADMIN_DEFAULT_PERMISSIONS)

    writer = _user(db, tenant_a.id, writer_role, f"writer-{uuid.uuid4().hex[:8]}@test.com")
    admin = _user(db, tenant_a.id, admin_role, f"admin-{uuid.uuid4().hex[:8]}@test.com")
    return {
        "tenant_a": tenant_a,
        "admin_role": admin_role,
        "writer_role": writer_role,
        "editor_role": editor_role,
        "foreign_admin": foreign_admin,
        "writer": writer,
        "admin": admin,
    }


def test_role_writer_cannot_grant_admin_permissions(roles_db):
    ctx = _setup(roles_db)
    client = _client(roles_db, ctx["writer"])

    created = client.post(
        "/roles",
        json={
            "name": "escalated",
            "permissions": ADMIN_DEFAULT_PERMISSIONS,
        },
    )
    assert created.status_code == 403

    updated = client.put(
        f"/roles/{ctx['editor_role'].id}",
        json={"permissions": ADMIN_DEFAULT_PERMISSIONS},
    )
    assert updated.status_code == 403
    roles_db.refresh(ctx["editor_role"])
    assert ctx["editor_role"].permissions["users"] == EDITOR_DEFAULT_PERMISSIONS["users"]


def test_role_writer_cannot_raise_own_role(roles_db):
    ctx = _setup(roles_db)
    client = _client(roles_db, ctx["writer"])
    raised = dict(ctx["writer_role"].permissions)
    raised["users"] = 3

    response = client.put(
        f"/roles/{ctx['writer_role'].id}",
        json={"permissions": raised},
    )
    assert response.status_code == 403
    roles_db.refresh(ctx["writer_role"])
    assert ctx["writer_role"].permissions["users"] == EDITOR_DEFAULT_PERMISSIONS["users"]
    assert ctx["writer_role"].permissions["roles"] == 2


def test_cannot_set_parent_role_from_another_tenant(roles_db):
    ctx = _setup(roles_db)
    client = _client(roles_db, ctx["admin"])

    created = client.post(
        "/roles",
        json={
            "name": "child",
            "permissions": EDITOR_DEFAULT_PERMISSIONS,
            "parent_role_id": str(ctx["foreign_admin"].id),
        },
    )
    assert created.status_code in (400, 404)

    updated = client.put(
        f"/roles/{ctx['editor_role'].id}",
        json={"parent_role_id": str(ctx["foreign_admin"].id)},
    )
    assert updated.status_code in (400, 404)
    roles_db.refresh(ctx["editor_role"])
    assert ctx["editor_role"].parent_role_id is None


def test_admin_can_create_editor_role(roles_db):
    ctx = _setup(roles_db)
    client = _client(roles_db, ctx["admin"])

    created = client.post(
        "/roles",
        json={
            "name": "custom-editor",
            "permissions": EDITOR_DEFAULT_PERMISSIONS,
        },
    )
    assert created.status_code == 201
    assert created.json()["name"] == "custom-editor"


def test_role_hierarchy_is_tenant_scoped(roles_db):
    ctx = _setup(roles_db)
    client = _client(roles_db, ctx["admin"])

    own = client.get(f"/roles/{ctx['editor_role'].id}/hierarchy")
    assert own.status_code == 200
    assert own.json()["role"]["id"] == str(ctx["editor_role"].id)

    foreign = client.get(f"/roles/{ctx['foreign_admin'].id}/hierarchy")
    assert foreign.status_code == 404
