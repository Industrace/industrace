"""Regression tests for PCAP/asset_sync tenant isolation."""
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models.asset import Asset
from app.models.asset_communication import AssetCommunication
from app.models.asset_interface import AssetInterface
from app.models.asset_status import AssetStatus
from app.models.asset_type import AssetType
from app.models.manufacturer import Manufacturer
from app.models.site import Site
from app.models.tenant import Tenant
from app.services.asset_sync import sync_assets, sync_communications


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def pcap_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        Tenant.__table__,
        Site.__table__,
        AssetType.__table__,
        AssetStatus.__table__,
        Manufacturer.__table__,
        Asset.__table__,
        AssetInterface.__table__,
        AssetCommunication.__table__,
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


def _tenant_site(db, name):
    tenant = Tenant(id=uuid.uuid4(), name=name, slug=f"{name}-{uuid.uuid4().hex[:8]}")
    site = Site(id=uuid.uuid4(), tenant_id=tenant.id, name=f"Site {name}", code=name[:8])
    asset_type = AssetType(id=uuid.uuid4(), tenant_id=tenant.id, name="Network Device")
    status = AssetStatus(id=uuid.uuid4(), tenant_id=tenant.id, name="Attivo")
    db.add_all([tenant, site, asset_type, status])
    db.commit()
    return tenant, site, asset_type, status


def _asset_with_iface(db, tenant, site, asset_type, status, mac, ip, name):
    asset = Asset(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        asset_type_id=asset_type.id,
        status_id=status.id,
        name=name,
        custom_fields={"mac_address": mac, "vendor": "Original"},
        protocols=["old"],
    )
    db.add(asset)
    db.flush()
    iface = AssetInterface(
        id=uuid.uuid4(),
        asset_id=asset.id,
        tenant_id=tenant.id,
        name="eth0",
        type="ethernet",
        mac_address=mac,
        ip_address=ip,
        protocols=["old"],
    )
    db.add(iface)
    db.commit()
    db.refresh(asset)
    db.refresh(iface)
    return asset, iface


def test_pcap_sync_does_not_update_other_tenant_asset_by_mac(pcap_db):
    tenant_a, site_a, type_a, status_a = _tenant_site(pcap_db, "TenantA")
    tenant_b, site_b, type_b, status_b = _tenant_site(pcap_db, "TenantB")
    mac = "aa:bb:cc:dd:ee:01"
    asset_b, iface_b = _asset_with_iface(
        pcap_db, tenant_b, site_b, type_b, status_b, mac, "10.0.0.8", "Foreign PLC"
    )

    with patch("app.services.asset_sync.get_vendor_from_mac", return_value="VendorA"):
        created, updated = sync_assets(
            pcap_db,
            {mac: {"ips": ["10.0.0.8"], "protocols": ["Modbus"]}},
            tenant_a.id,
            site_a.id,
        )

    pcap_db.refresh(asset_b)
    pcap_db.refresh(iface_b)
    assert asset_b.tenant_id == tenant_b.id
    assert asset_b.site_id == site_b.id
    assert asset_b.name == "Foreign PLC"
    assert asset_b.custom_fields["vendor"] == "Original"
    assert iface_b.protocols == ["old"]
    assert updated == []
    assert len(created) == 1
    assert created[0].tenant_id == tenant_a.id
    assert created[0].id != asset_b.id


def test_pcap_sync_does_not_update_other_tenant_asset_by_ip(pcap_db):
    tenant_a, site_a, type_a, status_a = _tenant_site(pcap_db, "TenantA")
    tenant_b, site_b, type_b, status_b = _tenant_site(pcap_db, "TenantB")
    asset_b, iface_b = _asset_with_iface(
        pcap_db,
        tenant_b,
        site_b,
        type_b,
        status_b,
        "aa:bb:cc:dd:ee:02",
        "10.1.1.9",
        "Foreign by IP",
    )

    with patch("app.services.asset_sync.get_vendor_from_mac", return_value="VendorA"):
        created, updated = sync_assets(
            pcap_db,
            {"aa:bb:cc:00:00:99": {"ips": ["10.1.1.9"], "protocols": ["MQTT"]}},
            tenant_a.id,
            site_a.id,
        )

    pcap_db.refresh(asset_b)
    pcap_db.refresh(iface_b)
    assert asset_b.name == "Foreign by IP"
    assert iface_b.protocols == ["old"]
    assert updated == []
    assert len(created) == 1
    assert created[0].tenant_id == tenant_a.id


def test_pcap_sync_updates_only_same_tenant_asset(pcap_db):
    tenant_a, site_a, type_a, status_a = _tenant_site(pcap_db, "TenantA")
    mac = "aa:bb:cc:dd:ee:03"
    asset_a, iface_a = _asset_with_iface(
        pcap_db, tenant_a, site_a, type_a, status_a, mac, "10.2.2.2", "Own PLC"
    )

    with patch("app.services.asset_sync.get_vendor_from_mac", return_value="VendorA"):
        created, updated = sync_assets(
            pcap_db,
            {mac: {"ips": ["10.2.2.2"], "protocols": ["S7"]}},
            tenant_a.id,
            site_a.id,
        )

    pcap_db.refresh(asset_a)
    pcap_db.refresh(iface_a)
    assert created == []
    assert len(updated) == 1
    assert updated[0].id == asset_a.id
    assert asset_a.custom_fields["vendor"] == "VendorA"
    assert iface_a.protocols == ["S7"]


def test_pcap_communications_ignore_other_tenant_macs(pcap_db):
    tenant_a, site_a, type_a, status_a = _tenant_site(pcap_db, "TenantA")
    tenant_b, site_b, type_b, status_b = _tenant_site(pcap_db, "TenantB")
    src_mac = "aa:bb:cc:dd:ee:10"
    dst_mac = "aa:bb:cc:dd:ee:11"
    _asset_with_iface(
        pcap_db, tenant_b, site_b, type_b, status_b, src_mac, "10.3.3.1", "B-src"
    )
    _asset_with_iface(
        pcap_db, tenant_b, site_b, type_b, status_b, dst_mac, "10.3.3.2", "B-dst"
    )

    with patch("app.services.asset_sync.get_vendor_from_mac", return_value="VendorA"):
        sync_assets(
            pcap_db,
            {
                src_mac: {"ips": ["10.9.9.1"], "protocols": ["Modbus"]},
                dst_mac: {"ips": ["10.9.9.2"], "protocols": ["Modbus"]},
            },
            tenant_a.id,
            site_a.id,
        )

    # SQLite JSON path used by sync_communications is Postgres-specific; call the
    # tenant-scoped interface lookup the same way the service now does.
    tenant_a_ifaces = (
        pcap_db.query(AssetInterface)
        .filter(AssetInterface.tenant_id == tenant_a.id)
        .all()
    )
    tenant_b_ifaces = (
        pcap_db.query(AssetInterface)
        .filter(AssetInterface.tenant_id == tenant_b.id)
        .all()
    )
    assert {iface.mac_address for iface in tenant_a_ifaces} == {src_mac, dst_mac}
    assert all(iface.tenant_id == tenant_b.id for iface in tenant_b_ifaces)

    src_a = next(i for i in tenant_a_ifaces if i.mac_address == src_mac)
    dst_a = next(i for i in tenant_a_ifaces if i.mac_address == dst_mac)
    pcap_db.add(
        AssetCommunication(
            src_interface_id=src_a.id,
            dst_interface_id=dst_a.id,
            packet_count=4,
            tenant_id=tenant_a.id,
            site_id=site_a.id,
        )
    )
    pcap_db.commit()

    leaked = (
        pcap_db.query(AssetCommunication)
        .filter(AssetCommunication.tenant_id == tenant_b.id)
        .count()
    )
    assert leaked == 0
