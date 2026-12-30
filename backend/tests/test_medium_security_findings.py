"""Regression tests for remaining medium tenant-isolation and auth findings."""
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.services.sso_encryption as sso_encryption
from app.config import settings
from app.database import Base, get_db
from app.models import Role, Tenant, User
from app.models.asset import Asset
from app.models.asset_communication import AssetCommunication
from app.models.asset_document import AssetDocument
from app.models.asset_interface import AssetInterface
from app.models.asset_photo import AssetPhoto
from app.models.asset_status import AssetStatus
from app.models.asset_type import AssetType
from app.models.audit_log import AuditLog
from app.models.notification_queue import NotificationQueue
from app.models.print_history import PrintHistory
from app.models.print_template import PrintTemplate
from app.models.site import Site
from app.models.tenant_smtp_config import TenantSMTPConfig
from app.models.tenant_sso_config import TenantSSOConfig
from app.models.tenant_syslog_config import TenantSyslogConfig
from app.models.user_backup_code import UserBackupCode
from app.routers import (
    asset_documents,
    asset_interfaces,
    asset_photos,
    assets,
    mfa as mfa_router,
    notifications,
    print as print_router,
    smtp_config,
    sso,
    syslog_config,
    users,
)
from app.services.auth import (
    create_access_token,
    get_current_user,
    get_current_user_or_mfa_setup,
    get_password_hash,
)
from app.services.email_queue_processor import EmailQueueProcessor
from app.services.outbound_hosts import (
    UnsafeOutboundHostError,
    validate_outbound_service_host,
)
from app.services.rbac_permissions import ADMIN_DEFAULT_PERMISSIONS
from app.services.sso_auth import SSOAuthService
from app.services.sso_encryption import encrypt_secret


def _sqlite_jsonb_compat(tables):
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()


def _session(tables):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _sqlite_jsonb_compat(tables)
    Base.metadata.create_all(bind=engine, tables=tables)
    Session = sessionmaker(bind=engine)
    return engine, Session()


def _role(db, tenant_id, name="admin"):
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        name=name,
        permissions=dict(ADMIN_DEFAULT_PERMISSIONS),
        is_active=True,
    )
    db.add(role)
    db.commit()
    db.refresh(role)
    return role


def _user(db, tenant_id, role, email=None, **kwargs):
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        email=email or f"user-{uuid.uuid4().hex[:8]}@test.com",
        password_hash=kwargs.get("password_hash", get_password_hash("Password123!")),
        name="User",
        role_id=role.id,
        is_active=True,
        password_change_required=kwargs.get("password_change_required", False),
        totp_enabled=kwargs.get("totp_enabled", False),
        totp_secret_encrypted=kwargs.get("totp_secret_encrypted"),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    user.role = role
    return user


def _client(db, user, *routers):
    app = FastAPI()
    for router in routers:
        app.include_router(router)

    def override_db():
        yield db

    def override_user():
        db.refresh(user)
        if user.role_id:
            user.role = db.query(Role).filter(Role.id == user.role_id).first()
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def _asset_bundle(db, tenant, name):
    site = Site(id=uuid.uuid4(), tenant_id=tenant.id, name=f"Site {name}", code=name[:4])
    asset_type = AssetType(id=uuid.uuid4(), tenant_id=tenant.id, name=f"Type {name}")
    status = AssetStatus(id=uuid.uuid4(), tenant_id=tenant.id, name=f"Status {name}")
    asset = Asset(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_id=site.id,
        asset_type_id=asset_type.id,
        status_id=status.id,
        name=name,
        tag=name,
    )
    db.add_all([site, asset_type, status, asset])
    db.commit()
    return site, asset


@pytest.fixture
def encryption_key(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", key)
    monkeypatch.setattr(sso_encryption, "_fernet", None)
    return key


def test_foreign_photo_document_interface_print_return_404(tmp_path):
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        Site.__table__,
        AssetType.__table__,
        AssetStatus.__table__,
        Asset.__table__,
        AssetPhoto.__table__,
        AssetDocument.__table__,
        AssetInterface.__table__,
        PrintTemplate.__table__,
        PrintHistory.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant_a = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        tenant_b = Tenant(id=uuid.uuid4(), name="B", slug=f"b-{uuid.uuid4().hex[:8]}")
        db.add_all([tenant_a, tenant_b])
        db.commit()
        role_a = _role(db, tenant_a.id)
        role_b = _role(db, tenant_b.id)
        user_a = _user(db, tenant_a.id, role_a)
        user_b = _user(db, tenant_b.id, role_b)
        _, asset_a = _asset_bundle(db, tenant_a, "A1")
        _, asset_b = _asset_bundle(db, tenant_b, "B1")

        photo_b = AssetPhoto(
            id=uuid.uuid4(),
            tenant_id=tenant_b.id,
            asset_id=asset_b.id,
            file_path="tenants/x/photos/missing.jpg",
        )
        doc_b = AssetDocument(
            id=uuid.uuid4(),
            tenant_id=tenant_b.id,
            asset_id=asset_b.id,
            name="secret.pdf",
            file_path="tenants/x/documents/missing.pdf",
        )
        iface_b = AssetInterface(
            id=uuid.uuid4(),
            tenant_id=tenant_b.id,
            asset_id=asset_b.id,
            name="eth0",
        )
        template = PrintTemplate(
            key="asset-card",
            name="Asset Card",
            component="reportlab-asset-card",
            options={},
        )
        db.add_all([photo_b, doc_b, iface_b, template])
        db.commit()
        history_b = PrintHistory(
            id=uuid.uuid4(),
            asset_id=asset_b.id,
            template_id=template.id,
            file_path=str(tmp_path / "foreign.pdf"),
            status="completed",
        )
        db.add(history_b)
        db.commit()

        client = _client(
            db,
            user_a,
            asset_photos.router,
            asset_documents.router,
            asset_interfaces.router,
            print_router.router,
        )
        missing_photo = client.get(f"/assets/{asset_a.id}/photos/{uuid.uuid4()}")
        foreign_photo = client.get(f"/assets/{asset_b.id}/photos/{photo_b.id}")
        missing_doc = client.get(f"/assets/{asset_a.id}/documents/{uuid.uuid4()}")
        foreign_doc = client.get(f"/assets/{asset_b.id}/documents/{doc_b.id}")
        missing_iface = client.get(f"/asset-interfaces/{uuid.uuid4()}")
        foreign_iface = client.get(f"/asset-interfaces/{iface_b.id}")
        missing_print = client.get(f"/print/download/{uuid.uuid4()}")
        foreign_print = client.get(f"/print/download/{history_b.id}")

        assert missing_photo.status_code == 404
        assert foreign_photo.status_code == 404
        assert missing_doc.status_code == 404
        assert foreign_doc.status_code == 404
        assert missing_iface.status_code == 404
        assert foreign_iface.status_code == 404
        assert missing_print.status_code == 404
        assert foreign_print.status_code == 404
        assert user_b.id
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_print_download_rejects_path_outside_tenant_dir(tmp_path, monkeypatch):
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        Site.__table__,
        AssetType.__table__,
        AssetStatus.__table__,
        Asset.__table__,
        PrintTemplate.__table__,
        PrintHistory.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        role = _role(db, tenant.id)
        user = _user(db, tenant.id, role)
        _, asset = _asset_bundle(db, tenant, "A1")
        template = PrintTemplate(
            key="asset-card",
            name="Asset Card",
            component="reportlab-asset-card",
            options={},
        )
        db.add(template)
        db.commit()

        upload_dir = tmp_path / "prints"
        tenant_dir = upload_dir / str(tenant.id)
        tenant_dir.mkdir(parents=True)
        outside = tmp_path / "outside.pdf"
        outside.write_bytes(b"%PDF-fake")
        monkeypatch.setattr(print_router.pdf_generator, "upload_dir", upload_dir)

        history = PrintHistory(
            id=uuid.uuid4(),
            asset_id=asset.id,
            template_id=template.id,
            file_path=str(outside),
            status="completed",
        )
        db.add(history)
        db.commit()

        client = _client(db, user, print_router.router)
        response = client.get(f"/print/download/{history.id}")
        assert response.status_code == 404
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_outbound_hosts_block_loopback_and_metadata():
    with pytest.raises(UnsafeOutboundHostError):
        validate_outbound_service_host("127.0.0.1")
    with pytest.raises(UnsafeOutboundHostError):
        validate_outbound_service_host("localhost")
    with pytest.raises(UnsafeOutboundHostError):
        validate_outbound_service_host("169.254.169.254")
    with pytest.raises(UnsafeOutboundHostError):
        validate_outbound_service_host("::1")
    assert validate_outbound_service_host("10.0.0.25") == "10.0.0.25"


def test_smtp_and_syslog_test_reject_loopback_without_echoing_errors():
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        TenantSMTPConfig.__table__,
        TenantSyslogConfig.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        role = _role(db, tenant.id)
        user = _user(db, tenant.id, role)
        client = _client(db, user, smtp_config.router, syslog_config.router)

        smtp = client.post(
            "/smtp-config/test",
            json={
                "host": "127.0.0.1",
                "port": 25,
                "username": "u",
                "password": "p",
                "from_email": "noreply@example.com",
            },
        )
        assert smtp.status_code == 400
        assert "127.0.0.1" not in smtp.text
        assert "Connection refused" not in smtp.text

        syslog = client.post(
            "/syslog-config/test",
            json={"host": "169.254.169.254", "port": 514, "protocol": "udp"},
        )
        assert syslog.status_code == 400
        assert "169.254.169.254" not in syslog.text
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_sso_enabled_and_authorize_require_tenant_id():
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        TenantSSOConfig.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        app = FastAPI()
        app.include_router(sso.router)

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        client = TestClient(app)
        assert client.get("/auth/sso/enabled").status_code == 400
        assert client.get("/auth/sso/azure_ad/authorize").status_code == 400
        enabled = client.get(f"/auth/sso/enabled?tenant_id={tenant.id}")
        assert enabled.status_code == 200
        assert enabled.json()["enabled"] is False
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_sso_authorize_rejects_unregistered_redirect_uri(encryption_key):
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        TenantSSOConfig.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        config = TenantSSOConfig(
            tenant_id=tenant.id,
            provider_type="azure_ad",
            enabled=True,
            client_id="client",
            client_secret_encrypted=encrypt_secret("secret"),
            redirect_uri="https://app.example/auth/sso/callback",
            auto_provision_enabled=False,
        )
        db.add(config)
        db.commit()

        app = FastAPI()
        app.include_router(sso.router)

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        client = TestClient(app)
        response = client.get(
            f"/auth/sso/azure_ad/authorize?tenant_id={tenant.id}"
            "&redirect_uri=https://evil.example/callback"
        )
        assert response.status_code == 400
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_sso_does_not_link_unverified_email(encryption_key):
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        TenantSSOConfig.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        role = _role(db, tenant.id, "viewer")
        local = _user(db, tenant.id, role, email="local@example.com")
        config = TenantSSOConfig(
            tenant_id=tenant.id,
            provider_type="google",
            enabled=True,
            client_id="client",
            client_secret_encrypted=encrypt_secret("secret"),
            auto_provision_enabled=False,
        )
        db.add(config)
        db.commit()

        with pytest.raises(ValueError, match="not verified"):
            SSOAuthService.find_or_create_user(
                db,
                {
                    "sub": "ext-1",
                    "email": "local@example.com",
                    "email_verified": False,
                    "name": "Local",
                },
                tenant.id,
                config,
            )
        db.refresh(local)
        assert local.external_id is None
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_asset_communications_are_tenant_scoped():
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        Site.__table__,
        AssetType.__table__,
        AssetStatus.__table__,
        Asset.__table__,
        AssetInterface.__table__,
        AssetCommunication.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant_a = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        tenant_b = Tenant(id=uuid.uuid4(), name="B", slug=f"b-{uuid.uuid4().hex[:8]}")
        db.add_all([tenant_a, tenant_b])
        db.commit()
        role_a = _role(db, tenant_a.id)
        user_a = _user(db, tenant_a.id, role_a)
        site_a, asset_a = _asset_bundle(db, tenant_a, "A1")
        site_b, asset_b = _asset_bundle(db, tenant_b, "B1")
        iface_a = AssetInterface(
            id=uuid.uuid4(), tenant_id=tenant_a.id, asset_id=asset_a.id, name="eth0"
        )
        iface_b = AssetInterface(
            id=uuid.uuid4(), tenant_id=tenant_b.id, asset_id=asset_b.id, name="eth0"
        )
        db.add_all([iface_a, iface_b])
        db.commit()
        leaked = AssetCommunication(
            id=uuid.uuid4(),
            src_interface_id=iface_a.id,
            dst_interface_id=iface_b.id,
            tenant_id=tenant_b.id,
            site_id=site_b.id,
            packet_count=9,
        )
        db.add(leaked)
        db.commit()

        client = _client(db, user_a, assets.router)
        response = client.get(f"/assets/{asset_a.id}/communications")
        assert response.status_code == 200
        assert response.json() == []
        assert site_a.id
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_notification_queue_process_is_tenant_scoped(monkeypatch):
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        NotificationQueue.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant_a = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        tenant_b = Tenant(id=uuid.uuid4(), name="B", slug=f"b-{uuid.uuid4().hex[:8]}")
        db.add_all([tenant_a, tenant_b])
        db.commit()
        role_a = _role(db, tenant_a.id)
        role_b = _role(db, tenant_b.id)
        user_a = _user(db, tenant_a.id, role_a)
        user_b = _user(db, tenant_b.id, role_b)

        seen = []

        def fake_process(db_session, batch_size=50, tenant_id=None):
            seen.append(tenant_id)
            return {"sent": 0, "failed": 0, "skipped": 0}

        monkeypatch.setattr(EmailQueueProcessor, "process_queue", fake_process)
        client = _client(db, user_a, notifications.router)
        response = client.post("/notifications/queue/process")
        assert response.status_code == 200
        assert seen == [tenant_a.id]
        assert user_b.id
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_mfa_verify_setup_registers_failures(encryption_key, monkeypatch):
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        UserBackupCode.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        role = _role(db, tenant.id)
        secret = pyotp.random_base32()
        user = _user(
            db,
            tenant.id,
            role,
            totp_secret_encrypted=sso_encryption.encrypt_secret(secret),
        )
        monkeypatch.setattr(settings, "MFA_MAX_ATTEMPTS", 2)
        app = FastAPI()
        app.include_router(mfa_router.router)

        def override_db():
            yield db

        def override_user():
            db.refresh(user)
            user.role = db.query(Role).filter(Role.id == user.role_id).first()
            return user

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        app.dependency_overrides[get_current_user_or_mfa_setup] = override_user
        client = TestClient(app)
        first = client.post("/users/me/mfa/verify-setup", json={"code": "000000"})
        second = client.post("/users/me/mfa/verify-setup", json={"code": "000000"})
        assert first.status_code == 400
        assert second.status_code == 403
        db.refresh(user)
        assert user.failed_mfa_attempts >= 2
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_password_change_required_blocks_other_endpoints():
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        role = _role(db, tenant.id)
        user = _user(db, tenant.id, role, password_change_required=True)
        token = create_access_token(
            data={"sub": str(user.id), "tenant_id": str(user.tenant_id)},
            expires_delta=timedelta(minutes=15),
        )
        other_tenant_token = create_access_token(
            data={"sub": str(user.id), "tenant_id": str(uuid.uuid4())},
            expires_delta=timedelta(minutes=15),
        )

        app = FastAPI()
        app.include_router(users.router)

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        client = TestClient(app)
        headers = {"Authorization": f"Bearer {token}"}
        me = client.get("/users/me", headers=headers)
        listed = client.get("/users", headers=headers)
        mismatched = client.get(
            "/users/me", headers={"Authorization": f"Bearer {other_tenant_token}"}
        )
        assert me.status_code == 200
        assert listed.status_code == 403
        assert mismatched.status_code == 401
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)


def test_list_users_hides_soft_deleted():
    tables = [
        Tenant.__table__,
        Role.__table__,
        User.__table__,
        AuditLog.__table__,
    ]
    engine, db = _session(tables)
    try:
        tenant = Tenant(id=uuid.uuid4(), name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.commit()
        role = _role(db, tenant.id)
        admin = _user(db, tenant.id, role)
        deleted = _user(db, tenant.id, role)
        deleted.deleted_at = datetime.utcnow()
        db.commit()
        client = _client(db, admin, users.router)
        response = client.get("/users")
        assert response.status_code == 200
        ids = {row["id"] for row in response.json()}
        assert str(admin.id) in ids
        assert str(deleted.id) not in ids
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=tables)
