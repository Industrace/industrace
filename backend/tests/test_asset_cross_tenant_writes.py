"""Regression tests for cross-tenant asset write isolation."""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.crud import assets as crud_assets
from app.database import Base, get_db
from app.models import Role, Tenant, User
from app.models.asset import Asset, asset_contacts
from app.models.asset_document import AssetDocument
from app.models.asset_interface import AssetInterface
from app.models.asset_photo import AssetPhoto
from app.models.asset_status import AssetStatus
from app.models.asset_type import AssetType
from app.models.audit_log import AuditLog
from app.models.contact import Contact
from app.models.location import Location, LocationFloorplan
from app.models.manufacturer import Manufacturer
from app.models.security_zone import SecurityZone
from app.models.site import Site
from app.models.tenant_syslog_config import TenantSyslogConfig
from app.routers import assets
from app.schemas.asset import AssetCustomFieldUpdate, AssetUpdate
from app.services.auth import get_current_user
from app.services.rbac_permissions import EDITOR_DEFAULT_PERMISSIONS


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def asset_db():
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
        Manufacturer.__table__,
        Location.__table__,
        LocationFloorplan.__table__,
        SecurityZone.__table__,
        Contact.__table__,
        Asset.__table__,
        asset_contacts,
        AssetInterface.__table__,
        AssetDocument.__table__,
        AssetPhoto.__table__,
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
        name="editor",
        permissions=EDITOR_DEFAULT_PERMISSIONS,
        is_active=True,
    )
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"user-{uuid.uuid4().hex[:8]}@test.com",
        password_hash="hash",
        name="Editor",
        role_id=role.id,
        is_active=True,
    )
    db.add_all([tenant, role, user])
    db.commit()
    db.refresh(user)
    user.role = role
    return tenant, user


def _asset(db, tenant, name, map_x=1.0, map_y=2.0):
    site = Site(id=uuid.uuid4(), tenant_id=tenant.id, name=f"Site {name}", code=name[:8])
    asset_type = AssetType(id=uuid.uuid4(), tenant_id=tenant.id, name=f"PLC {name}")
    status = AssetStatus(id=uuid.uuid4(), tenant_id=tenant.id, name=f"Active {name}")
    db.add_all([site, asset_type, status])
    db.flush()
    asset = Asset(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        asset_type_id=asset_type.id,
        status_id=status.id,
        name=name,
        custom_fields={"zone": "original"},
        map_x=map_x,
        map_y=map_y,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset


def _client(db, user):
    app = FastAPI()
    app.include_router(assets.router)

    def override_db():
        yield db

    def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def test_put_asset_denies_cross_tenant_update(asset_db):
    tenant_a, user_a = _tenant_user(asset_db, "A")
    tenant_b, _ = _tenant_user(asset_db, "B")
    victim = _asset(asset_db, tenant_b, "Victim")
    client = _client(asset_db, user_a)

    response = client.put(f"/assets/{victim.id}", json={"name": "Hijacked"})
    assert response.status_code == 404
    asset_db.refresh(victim)
    assert victim.name == "Victim"
    assert victim.tenant_id == tenant_b.id
    assert user_a.tenant_id == tenant_a.id


def test_patch_custom_fields_denies_cross_tenant_and_requires_user(asset_db):
    tenant_a, user_a = _tenant_user(asset_db, "A")
    tenant_b, _ = _tenant_user(asset_db, "B")
    victim = _asset(asset_db, tenant_b, "VictimCF")
    own = _asset(asset_db, tenant_a, "OwnCF")
    client = _client(asset_db, user_a)

    denied = client.patch(
        f"/assets/{victim.id}/custom-fields",
        json={"custom_fields": {"zone": "attacker"}},
    )
    assert denied.status_code == 404
    asset_db.refresh(victim)
    assert victim.custom_fields == {"zone": "original"}

    allowed = client.patch(
        f"/assets/{own.id}/custom-fields",
        json={"custom_fields": {"zone": "updated"}},
    )
    assert allowed.status_code == 200
    asset_db.refresh(own)
    assert own.custom_fields["zone"] == "updated"

    audit = (
        asset_db.query(AuditLog)
        .filter(AuditLog.entity == "Asset", AuditLog.action == "update_custom_fields")
        .all()
    )
    assert len(audit) == 1
    assert audit[0].tenant_id == tenant_a.id
    assert audit[0].user_id == user_a.id


def test_patch_position_denies_cross_tenant_without_writing(asset_db):
    tenant_a, user_a = _tenant_user(asset_db, "A")
    tenant_b, _ = _tenant_user(asset_db, "B")
    victim = _asset(asset_db, tenant_b, "VictimPos", map_x=10.0, map_y=20.0)
    client = _client(asset_db, user_a)

    response = client.patch(
        f"/assets/{victim.id}/position",
        json={"map_x": 99.0, "map_y": 88.0},
    )
    assert response.status_code == 404
    asset_db.refresh(victim)
    assert victim.map_x == 10.0
    assert victim.map_y == 20.0


def test_crud_helpers_enforce_tenant_before_write(asset_db):
    tenant_a, _ = _tenant_user(asset_db, "A")
    tenant_b, _ = _tenant_user(asset_db, "B")
    victim = _asset(asset_db, tenant_b, "VictimCrud", map_x=3.0, map_y=4.0)

    assert crud_assets.update_asset(
        asset_db, victim.id, AssetUpdate(name="Nope"), tenant_a.id
    ) is None
    assert crud_assets.update_asset_custom_fields(
        asset_db,
        victim.id,
        AssetCustomFieldUpdate(custom_fields={"zone": "nope"}),
        tenant_a.id,
    ) is None
    assert crud_assets.update_asset_position(
        asset_db, victim.id, 50.0, 60.0, tenant_a.id
    ) is None
    assert crud_assets.delete_asset(asset_db, victim.id, tenant_a.id) is False

    asset_db.refresh(victim)
    assert victim.name == "VictimCrud"
    assert victim.custom_fields == {"zone": "original"}
    assert victim.map_x == 3.0
    assert victim.map_y == 4.0
