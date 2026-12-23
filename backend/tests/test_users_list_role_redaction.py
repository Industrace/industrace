"""Regression tests for GET /users nested role exposure."""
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


def _tenant_with_roles(db):
    tenant = Tenant(id=uuid.uuid4(), name="Tenant", slug=f"t-{uuid.uuid4().hex[:8]}")
    admin_role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="admin",
        permissions=dict(ADMIN_DEFAULT_PERMISSIONS),
        is_active=True,
    )
    editor_role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="editor",
        permissions=dict(EDITOR_DEFAULT_PERMISSIONS),
        is_active=True,
    )
    admin_user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"admin-{uuid.uuid4().hex[:8]}@test.com",
        password_hash="hash",
        name="Admin",
        role_id=admin_role.id,
        is_active=True,
    )
    editor_user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"editor-{uuid.uuid4().hex[:8]}@test.com",
        password_hash="hash",
        name="Editor",
        role_id=editor_role.id,
        is_active=True,
    )
    db.add_all([tenant, admin_role, editor_role, admin_user, editor_user])
    db.commit()
    db.refresh(admin_user)
    db.refresh(editor_user)
    admin_user.role = admin_role
    editor_user.role = editor_role
    return admin_user, editor_user, admin_role


def _client(db, user):
    app = FastAPI()
    app.include_router(users.router)

    def override_db():
        yield db

    def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def test_editor_list_users_keeps_role_name_but_hides_permissions(users_db):
    admin_user, editor_user, admin_role = _tenant_with_roles(users_db)
    client = _client(users_db, editor_user)

    listed = client.get("/users")
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    admin_row = next(row for row in rows if row["id"] == str(admin_user.id))
    assert admin_row["role_id"] == str(admin_role.id)
    assert admin_row["role"]["name"] == "admin"
    assert admin_row["role"]["permissions"] == {}
    assert admin_row["role"]["parent_role_id"] is None

    detail = client.get(f"/users/{admin_user.id}")
    assert detail.status_code == 200
    assert detail.json()["role"]["name"] == "admin"
    assert detail.json()["role"]["permissions"] == {}


def test_admin_list_users_keeps_nested_role_permissions(users_db):
    admin_user, _, admin_role = _tenant_with_roles(users_db)
    client = _client(users_db, admin_user)

    listed = client.get("/users")
    assert listed.status_code == 200, listed.text
    admin_row = next(row for row in listed.json() if row["id"] == str(admin_user.id))
    assert admin_row["role"]["permissions"]["users"] == admin_role.permissions["users"]


def test_editor_create_and_update_user_hide_nested_role_permissions(users_db):
    admin_user, editor_user, admin_role = _tenant_with_roles(users_db)
    # Give editor users write so POST/PUT are allowed, but keep users < 3 for redaction.
    editor_user.role.permissions = dict(editor_user.role.permissions)
    editor_user.role.permissions["users"] = 2
    users_db.commit()
    users_db.refresh(editor_user)
    client = _client(users_db, editor_user)

    created = client.post(
        "/users",
        json={
            "name": "New Editor",
            "email": f"new-{uuid.uuid4().hex[:8]}@test.com",
            "password": "GoodPassword1!xx",
            "role_id": str(editor_user.role_id),
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["role"]["permissions"] == {}
    assert created.json()["role"]["name"] == "editor"

    updated = client.put(
        f"/users/{created.json()['id']}",
        json={"name": "Renamed Editor"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["role"]["permissions"] == {}
    assert updated.json()["name"] == "Renamed Editor"
