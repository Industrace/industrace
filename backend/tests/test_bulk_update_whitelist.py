"""Regression tests for bulk update field whitelist and FK tenant checks."""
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
from app.models.area import Area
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
from app.routers import assets, locations
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


def _bulk_permissions():
    perms = dict(ADMIN_DEFAULT_PERMISSIONS)
    perms["assets"] = 4
    perms["locations"] = 4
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
        Site.__table__,
        Area.__table__,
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


def _asset_bundle(db, tenant, name):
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
        custom_fields={},
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return site, asset


def _location(db, tenant, site, name):
    location = Location(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        name=name,
        description=name,
    )
    db.add(location)
    db.commit()
    db.refresh(location)
    return location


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


def test_bulk_update_assets_rejects_tenant_id_and_foreign_site(bulk_db):
    tenant_a, user_a = _tenant_user(bulk_db, "A")
    tenant_b, _ = _tenant_user(bulk_db, "B")
    _, asset_a = _asset_bundle(bulk_db, tenant_a, "Own")
    site_b, _ = _asset_bundle(bulk_db, tenant_b, "Foreign")
    client = _client(bulk_db, user_a, assets.router)

    tenant_write = client.post(
        "/assets/bulk-update",
        json={"ids": [str(asset_a.id)], "fields": {"tenant_id": str(tenant_b.id)}},
    )
    assert tenant_write.status_code == 400
    bulk_db.refresh(asset_a)
    assert asset_a.tenant_id == tenant_a.id

    foreign_site = client.post(
        "/assets/bulk-update",
        json={"ids": [str(asset_a.id)], "fields": {"site_id": str(site_b.id)}},
    )
    assert foreign_site.status_code == 400
    bulk_db.refresh(asset_a)
    assert asset_a.site_id != site_b.id

    allowed = client.post(
        "/assets/bulk-update",
        json={"ids": [str(asset_a.id)], "fields": {"name": "Renamed"}},
    )
    assert allowed.status_code == 200
    bulk_db.refresh(asset_a)
    assert asset_a.name == "Renamed"

    vlan_write = client.post(
        "/assets/bulk-update",
        json={"ids": [str(asset_a.id)], "fields": {"vlan": "10"}},
    )
    assert vlan_write.status_code == 400


def test_bulk_update_locations_rejects_tenant_id_and_foreign_site(bulk_db):
    tenant_a, user_a = _tenant_user(bulk_db, "A")
    tenant_b, _ = _tenant_user(bulk_db, "B")
    site_a, _ = _asset_bundle(bulk_db, tenant_a, "OwnLoc")
    site_b, _ = _asset_bundle(bulk_db, tenant_b, "ForeignLoc")
    location = _location(bulk_db, tenant_a, site_a, "Hall")
    client = _client(bulk_db, user_a, locations.router)

    tenant_write = client.post(
        "/locations/bulk-update",
        json={"ids": [str(location.id)], "fields": {"tenant_id": str(tenant_b.id)}},
    )
    assert tenant_write.status_code == 400
    bulk_db.refresh(location)
    assert location.tenant_id == tenant_a.id

    foreign_site = client.post(
        "/locations/bulk-update",
        json={"ids": [str(location.id)], "fields": {"site_id": str(site_b.id)}},
    )
    assert foreign_site.status_code == 400
    bulk_db.refresh(location)
    assert location.site_id == site_a.id

    allowed = client.post(
        "/locations/bulk-update",
        json={"ids": [str(location.id)], "fields": {"name": "Renamed Hall"}},
    )
    assert allowed.status_code == 200
    bulk_db.refresh(location)
    assert location.name == "Renamed Hall"
