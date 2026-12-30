"""Regression tests for tenant isolation of the vulnerability catalog and feeds."""
import uuid
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.crud import vulnerabilities as crud_vulns
from app.database import Base, get_db
from app.errors.error_codes import ErrorCode
from app.models import Role, Tenant, User
from app.models.asset import Asset
from app.models.asset_status import AssetStatus
from app.models.asset_type import AssetType
from app.models.audit_log import AuditLog
from app.models.site import Site
from app.models.vulnerability import AssetVulnerability, Vulnerability, VulnerabilityFeedSource
from app.routers import vulnerabilities
from app.schemas.vulnerability import VulnerabilityCreate, VulnerabilityFeedSourceUpdate
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS, EDITOR_DEFAULT_PERMISSIONS
from app.services.vulnerability_feed import _upsert_feed_vulnerability


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def vuln_db():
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
        Vulnerability.__table__,
        AssetVulnerability.__table__,
        VulnerabilityFeedSource.__table__,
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


def _tenant_user(db, permissions, name="Tenant"):
    tenant = Tenant(id=uuid.uuid4(), name=name, slug=f"t-{uuid.uuid4().hex[:8]}")
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="role",
        permissions=permissions,
        is_active=True,
    )
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"user-{uuid.uuid4().hex[:8]}@test.com",
        password_hash="hash",
        name="User",
        role_id=role.id,
        is_active=True,
    )
    db.add_all([tenant, role, user])
    db.commit()
    db.refresh(user)
    user.role = role
    return tenant, user


def _asset(db, tenant, name):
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
    return asset


def _client(db, user):
    app = FastAPI()
    app.include_router(vulnerabilities.router)

    def override_db():
        yield db

    def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def test_invalid_input_error_code_exists():
    assert ErrorCode.INVALID_INPUT.value == "INVALID_INPUT"


def test_tenant_created_vulnerability_is_owned_and_matched_in_tenant(vuln_db):
    tenant, user = _tenant_user(vuln_db, EDITOR_DEFAULT_PERMISSIONS)
    client = _client(vuln_db, user)

    with patch(
        "app.services.vulnerability_auto_match.VulnerabilityAutoMatcher.match_vulnerability_async"
    ) as match_async:
        response = client.post(
            "/vulnerabilities",
            json={"title": "Tenant finding", "severity": "high", "source": "custom"},
        )

    assert response.status_code == 201
    vuln_id = uuid.UUID(response.json()["id"])
    stored = vuln_db.query(Vulnerability).filter(Vulnerability.id == vuln_id).one()
    assert stored.contributed_by_tenant_id == tenant.id
    match_async.assert_called_once_with(vuln_id, tenant.id)


def test_affected_assets_count_is_tenant_scoped(vuln_db):
    tenant_a, user_a = _tenant_user(vuln_db, EDITOR_DEFAULT_PERMISSIONS, "A")
    tenant_b, _ = _tenant_user(vuln_db, EDITOR_DEFAULT_PERMISSIONS, "B")
    asset_a = _asset(vuln_db, tenant_a, "AssetA")
    asset_b = _asset(vuln_db, tenant_b, "AssetB")

    shared = Vulnerability(
        id=uuid.uuid4(),
        title="Shared CVE",
        cve_id="CVE-2026-0001",
        source="nvd",
        contributed_by_tenant_id=None,
    )
    vuln_db.add(shared)
    vuln_db.flush()
    vuln_db.add_all(
        [
            AssetVulnerability(
                id=uuid.uuid4(),
                tenant_id=tenant_a.id,
                asset_id=asset_a.id,
                vulnerability_id=shared.id,
            ),
            AssetVulnerability(
                id=uuid.uuid4(),
                tenant_id=tenant_b.id,
                asset_id=asset_b.id,
                vulnerability_id=shared.id,
            ),
        ]
    )
    vuln_db.commit()

    result = crud_vulns.get_vulnerabilities(vuln_db, tenant_id=tenant_a.id)
    item = next(row for row in result["items"] if row["cve_id"] == "CVE-2026-0001")
    assert item["affected_assets_count"] == 1
    assert user_a.tenant_id == tenant_a.id


def test_tenant_feed_upsert_does_not_overwrite_global_cve(vuln_db):
    tenant, _ = _tenant_user(vuln_db, EDITOR_DEFAULT_PERMISSIONS)
    global_row = Vulnerability(
        id=uuid.uuid4(),
        title="Official title",
        cve_id="CVE-2026-0002",
        source="nvd",
        severity="low",
        contributed_by_tenant_id=None,
    )
    vuln_db.add(global_row)
    vuln_db.commit()

    overlay_id = _upsert_feed_vulnerability(
        vuln_db,
        VulnerabilityCreate(
            title="Tenant overlay title",
            cve_id="CVE-2026-0002",
            source="custom",
            severity="critical",
        ),
        owner_tenant_id=tenant.id,
    )

    vuln_db.refresh(global_row)
    overlay = vuln_db.query(Vulnerability).filter(Vulnerability.id == overlay_id).one()
    assert global_row.title == "Official title"
    assert global_row.severity == "low"
    assert overlay.id != global_row.id
    assert overlay.contributed_by_tenant_id == tenant.id
    assert overlay.title == "Tenant overlay title"


def test_platform_feed_upsert_still_updates_global_cve(vuln_db):
    global_row = Vulnerability(
        id=uuid.uuid4(),
        title="Old NVD title",
        cve_id="CVE-2026-0003",
        source="nvd",
        contributed_by_tenant_id=None,
    )
    vuln_db.add(global_row)
    vuln_db.commit()

    updated_id = _upsert_feed_vulnerability(
        vuln_db,
        VulnerabilityCreate(
            title="Updated NVD title",
            cve_id="CVE-2026-0003",
            source="nvd",
        ),
        owner_tenant_id=None,
    )

    vuln_db.refresh(global_row)
    assert updated_id == global_row.id
    assert global_row.title == "Updated NVD title"
    assert global_row.contributed_by_tenant_id is None


def test_tenant_cannot_mutate_platform_feed(vuln_db):
    tenant, user = _tenant_user(vuln_db, ADMIN_DEFAULT_PERMISSIONS)
    platform_feed = VulnerabilityFeedSource(
        id=uuid.uuid4(),
        tenant_id=None,
        name="Platform NVD",
        source_type="nvd",
        feed_url="https://example.invalid/nvd",
        feed_format="json",
        sync_enabled=True,
    )
    tenant_feed = VulnerabilityFeedSource(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="Tenant feed",
        source_type="custom",
        feed_url="https://example.invalid/custom",
        feed_format="json",
        sync_enabled=True,
    )
    vuln_db.add_all([platform_feed, tenant_feed])
    vuln_db.commit()

    client = _client(vuln_db, user)
    listed = client.get("/vulnerabilities/feeds")
    assert listed.status_code == 200
    listed_ids = {item["id"] for item in listed.json()}
    assert str(platform_feed.id) in listed_ids
    assert str(tenant_feed.id) in listed_ids

    update = client.put(
        f"/vulnerabilities/feeds/{platform_feed.id}",
        json={"name": "Hijacked"},
    )
    assert update.status_code == 404
    vuln_db.refresh(platform_feed)
    assert platform_feed.name == "Platform NVD"

    deleted = client.delete(f"/vulnerabilities/feeds/{platform_feed.id}")
    assert deleted.status_code == 404
    assert (
        vuln_db.query(VulnerabilityFeedSource)
        .filter(VulnerabilityFeedSource.id == platform_feed.id)
        .first()
        is not None
    )

    sync = client.post(f"/vulnerabilities/feeds/{platform_feed.id}/sync")
    assert sync.status_code == 400
    assert "not found" in sync.json()["detail"].lower()

    own_update = crud_vulns.update_vulnerability_feed_source(
        vuln_db,
        tenant_feed.id,
        tenant.id,
        VulnerabilityFeedSourceUpdate(name="Renamed tenant feed"),
    )
    assert own_update is not None
    assert own_update.name == "Renamed tenant feed"


def test_tenant_admin_cannot_create_platform_feed(vuln_db):
    tenant, user = _tenant_user(vuln_db, ADMIN_DEFAULT_PERMISSIONS)
    client = _client(vuln_db, user)

    created = client.post(
        "/vulnerabilities/feeds",
        json={
            "name": "Attempted platform feed",
            "source_type": "custom",
            "feed_url": "https://example.invalid/custom",
            "feed_format": "json",
            "tenant_id": None,
        },
    )
    assert created.status_code == 201
    stored = (
        vuln_db.query(VulnerabilityFeedSource)
        .filter(VulnerabilityFeedSource.id == uuid.UUID(created.json()["id"]))
        .one()
    )
    assert stored.tenant_id == tenant.id
    assert stored.tenant_id is not None


def _vulnerability(db, title, contributed_by_tenant_id=None, cve_id=None):
    vuln = Vulnerability(
        id=uuid.uuid4(),
        title=title,
        source="custom",
        cve_id=cve_id,
        contributed_by_tenant_id=contributed_by_tenant_id,
    )
    db.add(vuln)
    db.commit()
    db.refresh(vuln)
    return vuln


def test_asset_vulnerability_link_requires_tenant_asset_and_visible_vuln(vuln_db):
    tenant_a, user_a = _tenant_user(vuln_db, ADMIN_DEFAULT_PERMISSIONS, "A")
    tenant_b, _ = _tenant_user(vuln_db, ADMIN_DEFAULT_PERMISSIONS, "B")
    asset_a = _asset(vuln_db, tenant_a, "Own")
    asset_b = _asset(vuln_db, tenant_b, "Foreign")
    global_vuln = _vulnerability(vuln_db, "Global CVE", cve_id="CVE-2024-0001")
    foreign_vuln = _vulnerability(
        vuln_db, "Tenant B overlay", contributed_by_tenant_id=tenant_b.id, cve_id="CVE-2024-0002"
    )
    client = _client(vuln_db, user_a)

    foreign_asset = client.post(
        f"/vulnerabilities/assets/{asset_b.id}",
        json={"vulnerability_id": str(global_vuln.id)},
    )
    assert foreign_asset.status_code == 404
    assert (
        vuln_db.query(AssetVulnerability)
        .filter(AssetVulnerability.asset_id == asset_b.id)
        .count()
        == 0
    )

    foreign_vuln_link = client.post(
        f"/vulnerabilities/assets/{asset_a.id}",
        json={"vulnerability_id": str(foreign_vuln.id)},
    )
    assert foreign_vuln_link.status_code == 404

    own_link = client.post(
        f"/vulnerabilities/assets/{asset_a.id}",
        json={"vulnerability_id": str(global_vuln.id)},
    )
    assert own_link.status_code == 201, own_link.text
    assert own_link.json()["asset_id"] == str(asset_a.id)
    assert own_link.json()["vulnerability_id"] == str(global_vuln.id)


def test_get_vulnerability_hides_foreign_overlay_and_prefers_own_overlay(vuln_db):
    tenant_a, user_a = _tenant_user(vuln_db, ADMIN_DEFAULT_PERMISSIONS, "A")
    tenant_b, _ = _tenant_user(vuln_db, ADMIN_DEFAULT_PERMISSIONS, "B")
    global_vuln = _vulnerability(vuln_db, "Global title", cve_id="CVE-2026-GET-1")
    own_overlay = _vulnerability(
        vuln_db,
        "Tenant A overlay",
        contributed_by_tenant_id=tenant_a.id,
        cve_id="CVE-2026-GET-1",
    )
    foreign_overlay = _vulnerability(
        vuln_db,
        "Tenant B overlay",
        contributed_by_tenant_id=tenant_b.id,
        cve_id="CVE-2026-GET-2",
    )
    client = _client(vuln_db, user_a)

    foreign = client.get(f"/vulnerabilities/{foreign_overlay.id}")
    assert foreign.status_code == 404

    preferred = client.get(f"/vulnerabilities/{global_vuln.id}")
    assert preferred.status_code == 200, preferred.text
    assert preferred.json()["id"] == str(own_overlay.id)
    assert preferred.json()["title"] == "Tenant A overlay"


def test_asset_vulnerability_list_does_not_serialize_foreign_overlay(vuln_db):
    tenant_a, user_a = _tenant_user(vuln_db, ADMIN_DEFAULT_PERMISSIONS, "A")
    tenant_b, _ = _tenant_user(vuln_db, ADMIN_DEFAULT_PERMISSIONS, "B")
    asset_a = _asset(vuln_db, tenant_a, "OwnAsset")
    foreign_overlay = _vulnerability(
        vuln_db,
        "Secret overlay title",
        contributed_by_tenant_id=tenant_b.id,
        cve_id="CVE-2026-LEAK-1",
    )
    vuln_db.add(
        AssetVulnerability(
            id=uuid.uuid4(),
            tenant_id=tenant_a.id,
            asset_id=asset_a.id,
            vulnerability_id=foreign_overlay.id,
        )
    )
    vuln_db.commit()

    client = _client(vuln_db, user_a)
    listed = client.get(f"/vulnerabilities/assets/{asset_a.id}")
    assert listed.status_code == 200, listed.text
    assert listed.json()
    assert listed.json()[0]["vulnerability"] is None
    assert "Secret overlay title" not in listed.text
