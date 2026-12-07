"""Tests for MCP / External API composite inventory (tenant isolation)."""
import json
import uuid

import pytest
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base
from app.models.area import Area
from app.models.asset import Asset
from app.models.asset_status import AssetStatus
from app.models.asset_type import AssetType
from app.models.asset_zone_membership import AssetZoneMembership
from app.models.asset_dependency import AssetDependency
from app.models.contact import Contact
from app.models.location import Location
from app.models.manufacturer import Manufacturer
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.vulnerability import AssetVulnerability, Vulnerability
from app.services.mcp_inventory import (
    InventoryError,
    get_asset_context,
    get_zone_compliance,
    list_discovered_devices,
    list_high_risk,
    search_inventory,
    tenant_overview,
)
from app.services.mcp_protocol import MAX_MCP_BATCH, handle_mcp_payload, handle_mcp_request
from app.services.tenant_features import set_iec62443_enabled


def _sqlite_jsonb_compat(tables, url: str) -> None:
    if not str(url).startswith("sqlite"):
        return
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def inventory_db(db_session):
    engine = db_session.get_bind()
    extra = [
        Manufacturer.__table__,
        Contact.__table__,
        Supplier.__table__,
        Area.__table__,
        Location.__table__,
        Vulnerability.__table__,
        AssetVulnerability.__table__,
        AssetZoneMembership.__table__,
        AssetDependency.__table__,
    ]
    _sqlite_jsonb_compat(extra, str(engine.url))
    Base.metadata.create_all(bind=engine, tables=extra)
    return db_session


def _type_status(db, tenant_id, suffix=""):
    asset_type = AssetType(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        name=f"PLC{suffix}",
    )
    status = AssetStatus(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        name=f"Active{suffix}",
    )
    db.add_all([asset_type, status])
    db.flush()
    return asset_type, status


def _asset(db, tenant, site, name, risk=1.0, tag=None, manufacturer=None):
    asset_type, status = _type_status(db, tenant.id, suffix=name)
    asset = Asset(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        asset_type_id=asset_type.id,
        status_id=status.id,
        name=name,
        tag=tag or name[:20],
        risk_score=risk,
        business_criticality="high",
        manufacturer_id=manufacturer.id if manufacturer else None,
    )
    db.add(asset)
    db.flush()
    return asset


def test_search_is_tenant_scoped(inventory_db, tenant, site):
    other = Tenant(id=uuid.uuid4(), name="Other", slug=f"other-{uuid.uuid4().hex[:8]}")
    inventory_db.add(other)
    inventory_db.flush()
    from app.models.site import Site

    other_site = Site(
        id=uuid.uuid4(), tenant_id=other.id, name="Other Site", code="OS1"
    )
    inventory_db.add(other_site)
    inventory_db.flush()

    visible = _asset(inventory_db, tenant, site, "Line PLC")
    _asset(inventory_db, other, other_site, "Secret PLC")
    inventory_db.commit()

    results = search_inventory(inventory_db, tenant.id, "PLC", limit=10)["results"]
    titles = {item["title"] for item in results if item["type"] == "asset"}
    assert visible.name in titles
    assert "Secret PLC" not in titles


def test_search_finds_linked_cve(inventory_db, tenant, site):
    asset = _asset(inventory_db, tenant, site, "HMI-01")
    vuln = Vulnerability(
        id=uuid.uuid4(),
        cve_id="CVE-2024-99991",
        title="Test ICS vuln",
        severity="critical",
        source="nvd",
    )
    inventory_db.add(vuln)
    inventory_db.flush()
    inventory_db.add(
        AssetVulnerability(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            asset_id=asset.id,
            vulnerability_id=vuln.id,
            status="unreviewed",
        )
    )
    inventory_db.commit()

    results = search_inventory(inventory_db, tenant.id, "CVE-2024-99991")["results"]
    types = {item["type"] for item in results}
    assert "cve" in types


def test_get_asset_context_hides_other_tenant(inventory_db, tenant, site):
    other = Tenant(id=uuid.uuid4(), name="Other", slug=f"other-{uuid.uuid4().hex[:8]}")
    inventory_db.add(other)
    inventory_db.flush()
    from app.models.site import Site

    other_site = Site(
        id=uuid.uuid4(), tenant_id=other.id, name="Other Site", code="OS2"
    )
    inventory_db.add(other_site)
    inventory_db.flush()
    foreign = _asset(inventory_db, other, other_site, "Foreign")
    inventory_db.commit()

    with pytest.raises(InventoryError) as exc:
        get_asset_context(inventory_db, tenant.id, foreign.id)
    assert exc.value.code == "ASSET_NOT_FOUND"


def test_get_asset_context_includes_risk_and_site(inventory_db, tenant, site):
    asset = _asset(inventory_db, tenant, site, "SCADA-01", risk=8.5, tag="SCADA-01")
    inventory_db.commit()
    ctx = get_asset_context(inventory_db, tenant.id, asset.id)
    assert ctx["name"] == "SCADA-01"
    assert ctx["risk_score"] == 8.5
    assert ctx["site"]["name"] == site.name
    assert ctx["vulnerabilities"]["total"] == 0


def test_list_high_risk_threshold(inventory_db, tenant, site):
    _asset(inventory_db, tenant, site, "Low", risk=2.0)
    hot = _asset(inventory_db, tenant, site, "Hot", risk=9.1)
    inventory_db.commit()
    payload = list_high_risk(inventory_db, tenant.id, limit=10)
    ids = {item["id"] for item in payload["assets"]}
    assert str(hot.id) in ids
    assert payload["threshold"] == 7.0
    assert all(item["risk_score"] >= 7 for item in payload["assets"])


def test_zone_compliance_feature_disabled(inventory_db, tenant, zone):
    tenant.settings = set_iec62443_enabled(tenant.settings, False)
    inventory_db.commit()
    with pytest.raises(InventoryError) as exc:
        get_zone_compliance(inventory_db, tenant.id, zone.id)
    assert exc.value.code == "FEATURE_DISABLED"


def test_zone_compliance_other_tenant(inventory_db, tenant, zone):
    other = Tenant(id=uuid.uuid4(), name="Other", slug=f"other-{uuid.uuid4().hex[:8]}")
    inventory_db.add(other)
    inventory_db.commit()
    with pytest.raises(InventoryError) as exc:
        get_zone_compliance(inventory_db, other.id, zone.id)
    assert exc.value.code == "ZONE_NOT_FOUND"


def test_tenant_overview_counts(inventory_db, tenant, site):
    _asset(inventory_db, tenant, site, "A", risk=8.0)
    _asset(inventory_db, tenant, site, "B", risk=1.0)
    inventory_db.commit()
    overview = tenant_overview(inventory_db, tenant.id)
    assert overview["total_assets"] == 2
    assert overview["high_risk_assets"] == 1
    assert overview["iec62443_enabled"] is True


def test_mcp_initialize_and_tools_list(inventory_db, tenant):
    init_body, status = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}},
        },
        inventory_db,
        tenant.id,
    )
    assert status == 200
    assert init_body["result"]["serverInfo"]["name"] == "industrace"
    assert "tools" in init_body["result"]["capabilities"]

    listed, status = handle_mcp_request(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        inventory_db,
        tenant.id,
    )
    assert status == 200
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert "search_inventory" in names
    assert "get_asset_context" in names
    assert "tenant_overview" in names


def test_mcp_tools_call_search(inventory_db, tenant, site):
    _asset(inventory_db, tenant, site, "Robot Arm")
    inventory_db.commit()
    body, status = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "search_inventory",
                "arguments": {"q": "Robot", "limit": 5},
            },
        },
        inventory_db,
        tenant.id,
    )
    assert status == 200
    assert body["result"]["isError"] is False
    payload = json.loads(body["result"]["content"][0]["text"])
    titles = [item["title"] for item in payload["results"] if item["type"] == "asset"]
    assert "Robot Arm" in titles


def test_mcp_tools_call_missing_asset_is_tool_error(inventory_db, tenant):
    body, status = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "get_asset_context",
                "arguments": {"asset_id": str(uuid.uuid4())},
            },
        },
        inventory_db,
        tenant.id,
    )
    assert status == 200
    assert body["result"]["isError"] is True
    payload = json.loads(body["result"]["content"][0]["text"])
    assert payload["error"] == "ASSET_NOT_FOUND"


def test_mcp_tools_call_internal_error_hides_exception(inventory_db, tenant, monkeypatch):
    secret = "secret-db-path-/var/lib/industrace/leak.db"

    def _boom(*_args, **_kwargs):
        raise RuntimeError(secret)

    monkeypatch.setattr(
        "app.services.mcp_protocol.search_inventory",
        _boom,
    )
    body, status = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "search_inventory",
                "arguments": {"q": "x", "limit": 1},
            },
        },
        inventory_db,
        tenant.id,
    )
    assert status == 200
    assert body["result"]["isError"] is True
    payload = json.loads(body["result"]["content"][0]["text"])
    assert payload["error"] == "INTERNAL_ERROR"
    assert payload["message"] == "Internal error"
    assert secret not in body["result"]["content"][0]["text"]


def test_mcp_initialized_notification_has_no_body(inventory_db, tenant):
    body, status = handle_mcp_request(
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        inventory_db,
        tenant.id,
    )
    assert status == 202
    assert body is None


def test_list_asset_vulnerabilities_and_impact(inventory_db, tenant, site):
    from app.services.mcp_inventory import get_impact, list_asset_vulnerabilities

    asset = _asset(inventory_db, tenant, site, "PLC-VULN")
    vuln = Vulnerability(
        id=uuid.uuid4(),
        cve_id="CVE-2021-12345",
        title="Firmware issue",
        severity="high",
        source="nvd",
    )
    inventory_db.add(vuln)
    inventory_db.flush()
    inventory_db.add(
        AssetVulnerability(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            asset_id=asset.id,
            vulnerability_id=vuln.id,
            status="unreviewed",
        )
    )
    inventory_db.commit()

    listed = list_asset_vulnerabilities(inventory_db, tenant.id, asset.id)
    assert listed["count"] == 1
    assert listed["vulnerabilities"][0]["cve_id"] == "CVE-2021-12345"

    impact = get_impact(inventory_db, tenant.id, asset.id)
    assert impact["asset_id"] == str(asset.id)
    assert impact["total_affected_assets"] == 0


def test_list_discovered_devices_open_only(inventory_db, tenant, site):
    from datetime import datetime, timezone

    from app.models.discovered_device import DeviceDiscoveryStatus, DiscoveredDevice
    from app.schemas.network_probe import NetworkProbeCreate
    from app.services.mcp_inventory import list_discovered_devices
    from app.services.network_probe_service import NetworkProbeService

    probe = NetworkProbeService.create_probe(
        inventory_db,
        tenant.id,
        NetworkProbeCreate(
            name="MCP-probe",
            site_id=site.id,
            interface_name="eth0",
        ),
    )
    now = datetime.now(timezone.utc)
    open_device = DiscoveredDevice(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        probe_id=probe.id,
        mac_address="AA:BB:CC:DD:EE:FF",
        ip_addresses=["10.1.1.8"],
        hostname="unknown-ot",
        first_seen=now,
        last_seen=now,
        status=DeviceDiscoveryStatus.DISCOVERED.value,
    )
    imported = DiscoveredDevice(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        probe_id=probe.id,
        mac_address="AA:BB:CC:DD:EE:00",
        ip_addresses=["10.1.1.9"],
        first_seen=now,
        last_seen=now,
        status=DeviceDiscoveryStatus.IMPORTED.value,
    )
    inventory_db.add_all([open_device, imported])
    inventory_db.commit()

    payload = list_discovered_devices(inventory_db, tenant.id)
    macs = {item["mac_address"] for item in payload["devices"]}
    assert "AA:BB:CC:DD:EE:FF" in macs
    assert "AA:BB:CC:DD:EE:00" not in macs


def test_discovered_device_status_must_be_known(inventory_db, tenant):
    with pytest.raises(InventoryError) as exc:
        list_discovered_devices(inventory_db, tenant.id, status="not-a-status")
    assert exc.value.http_status == 400


def test_asset_context_counts_every_vulnerability(inventory_db, tenant, site):
    asset = _asset(inventory_db, tenant, site, "Counted")
    rows = []
    for index in range(50):
        vuln = Vulnerability(
            id=uuid.uuid4(),
            cve_id=f"CVE-2024-{10000 + index}",
            title=f"Reviewed {index}",
            severity="low",
            source="nvd",
            cvss_v3_score=1.0,
        )
        rows.append(vuln)
        inventory_db.add(vuln)
    critical = Vulnerability(
        id=uuid.uuid4(),
        cve_id="CVE-2024-19999",
        title="Critical unreviewed",
        severity="critical",
        source="nvd",
        cvss_v3_score=10.0,
    )
    inventory_db.add(critical)
    inventory_db.flush()
    for vuln in rows:
        inventory_db.add(
            AssetVulnerability(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                asset_id=asset.id,
                vulnerability_id=vuln.id,
                status="patched",
            )
        )
    inventory_db.add(
        AssetVulnerability(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            asset_id=asset.id,
            vulnerability_id=critical.id,
            status="unreviewed",
        )
    )
    inventory_db.commit()

    context = get_asset_context(inventory_db, tenant.id, asset.id)
    assert context["vulnerabilities"]["total"] == 51
    assert context["vulnerabilities"]["unreviewed"] == 1
    assert context["vulnerabilities"]["top"][0]["cve_id"] == "CVE-2024-19999"


def test_search_redacts_contact_email(inventory_db, tenant):
    inventory_db.add(
        Contact(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            first_name="Ada",
            last_name="Lovelace",
            email="ada@example.com",
            phone1="+390000",
        )
    )
    inventory_db.commit()
    results = search_inventory(inventory_db, tenant.id, "Lovelace")["results"]
    contact = next(item for item in results if item["type"] == "contact")
    assert contact["title"] == "Ada Lovelace"
    assert contact["desc"] is None
    assert "ada@example.com" not in json.dumps(contact)


def test_mcp_batch_is_capped():
    payload, status = handle_mcp_payload(
        [{"jsonrpc": "2.0", "id": index, "method": "ping"} for index in range(MAX_MCP_BATCH + 1)],
        db=None,
        tenant_id=uuid.uuid4(),
    )
    assert status == 400
    assert payload["error"]["code"] == -32600


def test_official_ics_feed_does_not_rewrite_nvd_row(inventory_db, tenant):
    from app.services.ics_advisory_feed import store_ics_advisory_csv

    cve_id = "CVE-2026-63017"
    original = Vulnerability(
        id=uuid.uuid4(),
        cve_id=cve_id,
        title="Original NVD title",
        severity="low",
        source="nvd",
        cvss_v3_score=1.0,
        affected_products=["KeepMe"],
    )
    inventory_db.add(original)
    inventory_db.commit()

    csv_text = """icsad_ID,Original_Release_Date,Last_Updated,Year,ICS-CERT_Number,ICS-CERT_Advisory_Title,Vendor,Product,Products_Affected,CVE_Number,Cumulative_CVSS,CVSS_Severity,CWE_Number,Critical_Infrastructure_Sector,Product_Distribution,Company_Headquarters,License
1,11/3/2026,11/5/2026,2026,ICSA-26-307-01,Poisoned title,EvilVendor,EvilProduct,EvilProduct 1.0,CVE-2026-63017,9.0,Critical,CWE-89,Energy,Worldwide,Canada,Open
"""
    store_ics_advisory_csv(
        inventory_db, csv_text, tenant.id, auto_match=False, tenant_scoped=False
    )
    inventory_db.refresh(original)
    assert original.title == "Original NVD title"
    assert original.affected_products == ["KeepMe"]
    assert original.severity == "low"
    assert original.source == "nvd"


def test_tenant_ics_upload_is_hidden_from_other_tenants(inventory_db, tenant):
    from app.crud.vulnerabilities import get_vulnerability, get_vulnerabilities
    from app.services.ics_advisory_feed import store_ics_advisory_csv

    other = Tenant(id=uuid.uuid4(), name="Other", slug=f"other-{uuid.uuid4().hex[:8]}")
    inventory_db.add(other)
    inventory_db.commit()

    csv_text = """icsad_ID,Original_Release_Date,Last_Updated,Year,ICS-CERT_Number,ICS-CERT_Advisory_Title,Vendor,Product,Products_Affected,CVE_Number,Cumulative_CVSS,CVSS_Severity,CWE_Number,Critical_Infrastructure_Sector,Product_Distribution,Company_Headquarters,License
1,1/2/2024,1/2/2024,2024,ICSA-24-001-09,Tenant only advisory,TenantVendor,TenantProduct,TenantProduct 1.0,CVE-2024-42424,8.0,High,CWE-79,Energy,Worldwide,Italy,Open
"""
    store_ics_advisory_csv(
        inventory_db, csv_text, tenant.id, auto_match=False, tenant_scoped=True
    )
    stored = (
        inventory_db.query(Vulnerability)
        .filter(Vulnerability.cve_id == "CVE-2024-42424")
        .one()
    )
    assert stored.contributed_by_tenant_id == tenant.id
    assert get_vulnerability(inventory_db, stored.id, tenant.id) is not None
    assert get_vulnerability(inventory_db, stored.id, other.id) is None

    visible = get_vulnerabilities(
        inventory_db, cve_id="CVE-2024-42424", tenant_id=other.id
    )
    assert visible["total"] == 0
    own = get_vulnerabilities(
        inventory_db, cve_id="CVE-2024-42424", tenant_id=tenant.id
    )
    assert own["total"] == 1
