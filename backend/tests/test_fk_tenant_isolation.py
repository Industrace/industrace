"""Regression tests for cross-tenant FK checks on create/update paths."""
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
from app.models.asset import Asset, asset_contacts, asset_suppliers
from app.models.asset_connection import AssetConnection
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
from app.models.site import Site, site_contacts
from app.models.tenant_syslog_config import TenantSyslogConfig
from app.routers import areas, asset_connections, asset_interfaces, assets, locations, security_zones, sites
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


def _permissions():
    perms = dict(ADMIN_DEFAULT_PERMISSIONS)
    perms["assets"] = 4
    perms["locations"] = 4
    perms["sites"] = 3
    perms["areas"] = 3
    perms["security_zones"] = 3
    return perms


@pytest.fixture
def fk_db():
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
        site_contacts,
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
        asset_suppliers,
        AssetInterface.__table__,
        AssetConnection.__table__,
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
        permissions=_permissions(),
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


def _bundle(db, tenant, name):
    site = Site(id=uuid.uuid4(), tenant_id=tenant.id, name=f"Site {name}", code=name[:8])
    asset_type = AssetType(id=uuid.uuid4(), tenant_id=tenant.id, name=f"PLC {name}")
    status = AssetStatus(id=uuid.uuid4(), tenant_id=tenant.id, name=f"Active {name}")
    db.add_all([site, asset_type, status])
    db.flush()
    area = Area(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        name=f"Area {name}",
        code=f"A{name[:6]}",
    )
    location = Location(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        name=f"Loc {name}",
        description=name,
    )
    zone = SecurityZone(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name=f"Zone {name}",
        site_id=site.id,
    )
    db.add_all([area, location, zone])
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
    db.flush()
    iface = AssetInterface(
        id=uuid.uuid4(),
        asset_id=asset.id,
        tenant_id=tenant.id,
        name=f"eth-{name}",
        type="ethernet",
    )
    db.add(iface)
    db.commit()
    db.refresh(asset)
    db.refresh(iface)
    return {
        "site": site,
        "asset_type": asset_type,
        "status": status,
        "area": area,
        "location": location,
        "zone": zone,
        "asset": asset,
        "iface": iface,
    }


def _client(db, user, *routers):
    app = FastAPI()
    for router in routers:
        app.include_router(router)

    def override_db():
        yield db

    def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def test_asset_create_update_rejects_foreign_fks(fk_db):
    tenant_a, user_a = _tenant_user(fk_db, "A")
    tenant_b, _ = _tenant_user(fk_db, "B")
    own = _bundle(fk_db, tenant_a, "Own")
    foreign = _bundle(fk_db, tenant_b, "Foreign")
    client = _client(fk_db, user_a, assets.router)

    created = client.post(
        "/assets",
        json={
            "name": "New asset",
            "site_id": str(foreign["site"].id),
            "asset_type_id": str(own["asset_type"].id),
            "status_id": str(own["status"].id),
        },
    )
    assert created.status_code == 400

    ok = client.post(
        "/assets",
        json={
            "name": "New asset",
            "site_id": str(own["site"].id),
            "asset_type_id": str(own["asset_type"].id),
            "status_id": str(own["status"].id),
        },
    )
    assert ok.status_code == 200, ok.text

    updated = client.put(
        f"/assets/{own['asset'].id}",
        json={"location_id": str(foreign["location"].id)},
    )
    assert updated.status_code == 400
    fk_db.refresh(own["asset"])
    assert own["asset"].location_id != foreign["location"].id

    zone_update = client.put(
        f"/assets/{own['asset'].id}",
        json={"security_zone_id": str(foreign["zone"].id)},
    )
    assert zone_update.status_code == 400


def test_asset_create_accepts_global_type_and_status(fk_db):
    tenant_a, user_a = _tenant_user(fk_db, "A")
    own = _bundle(fk_db, tenant_a, "Own")
    global_type = AssetType(id=uuid.uuid4(), tenant_id=None, name="Global PLC")
    global_status = AssetStatus(id=uuid.uuid4(), tenant_id=None, name="Global Active")
    fk_db.add_all([global_type, global_status])
    fk_db.commit()
    client = _client(fk_db, user_a, assets.router)

    created = client.post(
        "/assets",
        json={
            "name": "Uses global catalog",
            "site_id": str(own["site"].id),
            "asset_type_id": str(global_type.id),
            "status_id": str(global_status.id),
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["asset_type_id"] == str(global_type.id)
    assert created.json()["status_id"] == str(global_status.id)


def test_location_area_site_zone_reject_foreign_fks(fk_db):
    tenant_a, user_a = _tenant_user(fk_db, "A")
    tenant_b, _ = _tenant_user(fk_db, "B")
    own = _bundle(fk_db, tenant_a, "Own")
    foreign = _bundle(fk_db, tenant_b, "Foreign")

    locations_client = _client(fk_db, user_a, locations.router)
    loc_create = locations_client.post(
        "/locations",
        json={
            "site_id": str(foreign["site"].id),
            "name": "Hall",
            "description": "Hall",
        },
    )
    assert loc_create.status_code == 400
    loc_update = locations_client.put(
        f"/locations/{own['location'].id}",
        json={"area_id": str(foreign["area"].id)},
    )
    assert loc_update.status_code == 400

    areas_client = _client(fk_db, user_a, areas.router)
    area_create = areas_client.post(
        "/areas",
        json={
            "name": "New area",
            "code": "NAREA",
            "site_id": str(foreign["site"].id),
        },
    )
    assert area_create.status_code == 400
    area_update = areas_client.put(
        f"/areas/{own['area'].id}",
        json={"site_id": str(foreign["site"].id)},
    )
    assert area_update.status_code == 400

    sites_client = _client(fk_db, user_a, sites.router)
    site_create = sites_client.post(
        "/sites",
        json={
            "name": "Child site",
            "code": "CHILD",
            "parent_id": str(foreign["site"].id),
        },
    )
    assert site_create.status_code == 400
    site_update = sites_client.put(
        f"/sites/{own['site'].id}",
        json={"parent_id": str(foreign["site"].id)},
    )
    assert site_update.status_code == 400

    zones_client = _client(fk_db, user_a, security_zones.router)
    zone_create = zones_client.post(
        "/security-zones",
        json={"name": "New zone", "site_id": str(foreign["site"].id)},
    )
    assert zone_create.status_code == 400
    zone_update = zones_client.put(
        f"/security-zones/{own['zone'].id}",
        json={"site_id": str(foreign["site"].id)},
    )
    assert zone_update.status_code == 400


def test_connections_and_interfaces_reject_foreign_fks(fk_db):
    tenant_a, user_a = _tenant_user(fk_db, "A")
    tenant_b, _ = _tenant_user(fk_db, "B")
    own = _bundle(fk_db, tenant_a, "Own")
    foreign = _bundle(fk_db, tenant_b, "Foreign")
    own_child = Asset(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        site_id=own["site"].id,
        asset_type_id=own["asset_type"].id,
        status_id=own["status"].id,
        name="Own child",
        custom_fields={},
    )
    fk_db.add(own_child)
    fk_db.flush()
    child_iface = AssetInterface(
        id=uuid.uuid4(),
        asset_id=own_child.id,
        tenant_id=tenant_a.id,
        name="eth-child",
        type="ethernet",
    )
    fk_db.add(child_iface)
    fk_db.commit()

    iface_client = _client(fk_db, user_a, asset_interfaces.router)
    iface_create = iface_client.post(
        "/asset-interfaces/",
        json={
            "asset_id": str(foreign["asset"].id),
            "tenant_id": str(tenant_a.id),
            "name": "stolen",
            "type": "ethernet",
        },
    )
    assert iface_create.status_code == 404

    conn_client = _client(fk_db, user_a, asset_connections.router)
    foreign_conn = conn_client.post(
        f"/assets/{own['asset'].id}/connections",
        json={
            "local_interface_id": str(own["iface"].id),
            "remote_interface_id": str(foreign["iface"].id),
            "child_asset_id": str(foreign["asset"].id),
        },
    )
    assert foreign_conn.status_code == 400

    ok_conn = conn_client.post(
        f"/assets/{own['asset'].id}/connections",
        json={
            "local_interface_id": str(own["iface"].id),
            "remote_interface_id": str(child_iface.id),
            "child_asset_id": str(own_child.id),
            "connection_type": "ethernet",
        },
    )
    assert ok_conn.status_code == 200, ok_conn.text
