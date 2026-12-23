"""Regression tests for global asset type write isolation."""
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
from app.models.asset import Asset
from app.models.asset_status import AssetStatus
from app.models.asset_type import AssetType
from app.models.audit_log import AuditLog
from app.models.site import Site
from app.routers import asset_statuses, asset_types
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def types_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        Site.__table__,
        AssetType.__table__,
        AssetStatus.__table__,
        Asset.__table__,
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


def _admin(db):
    tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"t-{uuid.uuid4().hex[:8]}")
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="admin",
        permissions=ADMIN_DEFAULT_PERMISSIONS,
        is_active=True,
    )
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"admin-{uuid.uuid4().hex[:8]}@test.com",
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


def test_global_asset_type_is_readable_but_not_mutable(types_db):
    tenant, user = _admin(types_db)
    global_type = AssetType(id=uuid.uuid4(), tenant_id=None, name="Global PLC")
    own_type = AssetType(id=uuid.uuid4(), tenant_id=tenant.id, name="Tenant PLC")
    types_db.add_all([global_type, own_type])
    types_db.commit()

    client = _client(types_db, user, asset_types.router)
    listed = client.get("/asset-types")
    assert listed.status_code == 200
    listed_ids = {item["id"] for item in listed.json()}
    assert str(global_type.id) in listed_ids
    assert str(own_type.id) in listed_ids

    fetched = client.get(f"/asset-types/{global_type.id}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Global PLC"

    updated = client.put(
        f"/asset-types/{global_type.id}",
        json={"name": "Hijacked"},
    )
    assert updated.status_code == 404
    types_db.refresh(global_type)
    assert global_type.name == "Global PLC"

    deleted = client.delete(f"/asset-types/{global_type.id}")
    assert deleted.status_code == 404
    assert (
        types_db.query(AssetType).filter(AssetType.id == global_type.id).first()
        is not None
    )

    own_update = client.put(
        f"/asset-types/{own_type.id}",
        json={"name": "Renamed PLC"},
    )
    assert own_update.status_code == 200
    types_db.refresh(own_type)
    assert own_type.name == "Renamed PLC"


def test_global_asset_status_cannot_be_mutated(types_db):
    tenant, user = _admin(types_db)
    global_status = AssetStatus(id=uuid.uuid4(), tenant_id=None, name="Global Active")
    own_status = AssetStatus(id=uuid.uuid4(), tenant_id=tenant.id, name="Tenant Active")
    types_db.add_all([global_status, own_status])
    types_db.commit()

    client = _client(types_db, user, asset_statuses.router)
    updated = client.put(
        f"/asset-statuses/{global_status.id}",
        json={"name": "Hijacked"},
    )
    assert updated.status_code == 404
    types_db.refresh(global_status)
    assert global_status.name == "Global Active"

    deleted = client.delete(f"/asset-statuses/{global_status.id}")
    assert deleted.status_code == 404
    assert (
        types_db.query(AssetStatus).filter(AssetStatus.id == global_status.id).first()
        is not None
    )

    own_update = client.put(
        f"/asset-statuses/{own_status.id}",
        json={"name": "Renamed Active"},
    )
    assert own_update.status_code == 200
    types_db.refresh(own_status)
    assert own_status.name == "Renamed Active"
