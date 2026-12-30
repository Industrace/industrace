"""Regression tests for manufacturer/contact bulk update whitelist."""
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
from app.models.contact import Contact
from app.models.manufacturer import Manufacturer
from app.models.tenant_syslog_config import TenantSyslogConfig
from app.routers import contacts, manufacturers
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


def _bulk_permissions():
    perms = dict(ADMIN_DEFAULT_PERMISSIONS)
    perms["manufacturers"] = 4
    perms["contacts"] = 4
    return perms


@pytest.fixture
def bulk_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        Manufacturer.__table__,
        Contact.__table__,
        AuditLog.__table__,
        TenantSyslogConfig.__table__,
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


def _tenant_user(db, name):
    tenant = Tenant(id=uuid.uuid4(), name=name, slug=f"t-{uuid.uuid4().hex[:8]}")
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="admin",
        permissions=_bulk_permissions(),
        is_active=True,
    )
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"user-{uuid.uuid4().hex[:8]}@test.com",
        password_hash="hash",
        name="Admin",
        role_id=role.id,
        is_active=True,
    )
    db.add_all([tenant, role, user])
    db.commit()
    db.refresh(user)
    user.role = role
    return tenant, user


def _client(db, user, router):
    app = FastAPI()
    app.include_router(router)

    def override_db():
        yield db

    def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def test_bulk_update_manufacturers_rejects_tenant_id(bulk_db):
    tenant_a, user_a = _tenant_user(bulk_db, "A")
    tenant_b, _ = _tenant_user(bulk_db, "B")
    manufacturer = Manufacturer(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        name=f"Vendor-{uuid.uuid4().hex[:8]}",
        description="old",
    )
    bulk_db.add(manufacturer)
    bulk_db.commit()
    client = _client(bulk_db, user_a, manufacturers.router)

    tenant_write = client.post(
        "/manufacturers/bulk-update",
        json={"ids": [str(manufacturer.id)], "fields": {"tenant_id": str(tenant_b.id)}},
    )
    assert tenant_write.status_code == 400
    bulk_db.refresh(manufacturer)
    assert manufacturer.tenant_id == tenant_a.id

    allowed = client.post(
        "/manufacturers/bulk-update",
        json={"ids": [str(manufacturer.id)], "fields": {"description": "new"}},
    )
    assert allowed.status_code == 200, allowed.text
    bulk_db.refresh(manufacturer)
    assert manufacturer.description == "new"


def test_bulk_update_contacts_rejects_tenant_id(bulk_db):
    tenant_a, user_a = _tenant_user(bulk_db, "A")
    tenant_b, _ = _tenant_user(bulk_db, "B")
    contact = Contact(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        first_name="Ada",
        last_name="Lovelace",
        notes="old",
    )
    bulk_db.add(contact)
    bulk_db.commit()
    client = _client(bulk_db, user_a, contacts.router)

    tenant_write = client.post(
        "/contacts/bulk-update",
        json={"ids": [str(contact.id)], "fields": {"tenant_id": str(tenant_b.id)}},
    )
    assert tenant_write.status_code == 400
    bulk_db.refresh(contact)
    assert contact.tenant_id == tenant_a.id

    allowed = client.post(
        "/contacts/bulk-update",
        json={"ids": [str(contact.id)], "fields": {"notes": "updated"}},
    )
    assert allowed.status_code == 200, allowed.text
    bulk_db.refresh(contact)
    assert contact.notes == "updated"
