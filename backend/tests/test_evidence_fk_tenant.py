"""Regression tests for evidence FK tenant checks and relationship name leaks."""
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
from app.models.conduit import Conduit
from app.models.evidence import Evidence
from app.models.security_capability import SecurityCapability
from app.models.security_zone import SecurityZone
from app.models.site import Site
from app.models.sr_assessment import SRAssessment
from app.models.security_requirement import SecurityRequirement
from app.routers import evidence
from app.services.auth import get_current_user
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


@pytest.fixture
def evidence_db():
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
        SecurityZone.__table__,
        Conduit.__table__,
        SecurityCapability.__table__,
        SecurityRequirement.__table__,
        SRAssessment.__table__,
        Evidence.__table__,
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


def _tenant_user(db, name):
    tenant = Tenant(id=uuid.uuid4(), name=name, slug=f"t-{uuid.uuid4().hex[:8]}")
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="admin",
        permissions=dict(ADMIN_DEFAULT_PERMISSIONS),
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


def _zone(db, tenant, name):
    zone = SecurityZone(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name=name,
        security_level_target=2,
        compliance_status="not_assessed",
    )
    db.add(zone)
    db.commit()
    db.refresh(zone)
    return zone


def _client(db, user):
    app = FastAPI()
    app.include_router(evidence.router)

    def override_db():
        yield db

    def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def test_create_evidence_rejects_foreign_asset_and_zone(evidence_db):
    tenant_a, user_a = _tenant_user(evidence_db, "A")
    tenant_b, _ = _tenant_user(evidence_db, "B")
    foreign_asset = _asset(evidence_db, tenant_b, "ForeignAsset")
    foreign_zone = _zone(evidence_db, tenant_b, "ForeignZone")
    client = _client(evidence_db, user_a)

    asset_resp = client.post(
        "/evidence",
        json={
            "source": "manual",
            "description": "cross tenant asset",
            "asset_id": str(foreign_asset.id),
        },
    )
    assert asset_resp.status_code == 400

    zone_resp = client.post(
        "/evidence",
        json={
            "source": "manual",
            "description": "cross tenant zone",
            "zone_id": str(foreign_zone.id),
        },
    )
    assert zone_resp.status_code == 400
    assert evidence_db.query(Evidence).count() == 0


def test_create_evidence_accepts_same_tenant_asset(evidence_db):
    tenant_a, user_a = _tenant_user(evidence_db, "A")
    asset = _asset(evidence_db, tenant_a, "OwnAsset")
    client = _client(evidence_db, user_a)

    response = client.post(
        "/evidence",
        json={
            "source": "manual",
            "description": "own asset evidence",
            "asset_id": str(asset.id),
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["asset_id"] == str(asset.id)
    assert response.json()["asset_name"] == "OwnAsset"


def test_get_evidence_does_not_leak_foreign_asset_name(evidence_db):
    tenant_a, user_a = _tenant_user(evidence_db, "A")
    tenant_b, _ = _tenant_user(evidence_db, "B")
    foreign_asset = _asset(evidence_db, tenant_b, "SecretForeignName")
    leaked = Evidence(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        source="manual",
        description="legacy foreign fk",
        asset_id=foreign_asset.id,
        created_by=user_a.id,
    )
    evidence_db.add(leaked)
    evidence_db.commit()

    client = _client(evidence_db, user_a)
    response = client.get(f"/evidence/{leaked.id}")
    assert response.status_code == 200, response.text
    assert response.json()["asset_name"] is None
    assert "SecretForeignName" not in response.text
