"""Regression tests for SSO MFA gate, OIDC signature checks, and URL safety."""
import asyncio
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwt as jose_jwt
from jose.utils import base64url_encode

from app.services.mfa import evaluate_login_mfa_gate
from app.services.sso_auth import SSOAuthService
from app.services.url_safety import UnsafeURLError, validate_sso_url


def _rsa_jwk():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_numbers = private_key.public_key().public_numbers()

    def _b64(value: int) -> str:
        length = (value.bit_length() + 7) // 8
        return base64url_encode(value.to_bytes(length, "big")).decode()

    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    jwk = {
        "kty": "RSA",
        "kid": "test-key",
        "use": "sig",
        "alg": "RS256",
        "n": _b64(public_numbers.n),
        "e": _b64(public_numbers.e),
    }
    return pem, jwk


def test_sso_mfa_gate_requires_verify_when_totp_enabled():
    user = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        totp_enabled=True,
        mfa_locked_until=None,
        password_hash=None,
        role=None,
    )
    tenant = SimpleNamespace(settings={})
    gate = evaluate_login_mfa_gate(user, tenant)
    assert gate["action"] == "verify"
    assert gate["mfa_token"]


def test_sso_mfa_gate_allows_when_totp_disabled():
    user = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        totp_enabled=False,
        mfa_locked_until=None,
        password_hash=None,
        role=None,
    )
    tenant = SimpleNamespace(settings={"mfa_policy": "required_all"})
    gate = evaluate_login_mfa_gate(user, tenant)
    assert gate["action"] == "allow"


def test_sso_mfa_gate_requires_setup_for_sso_user_past_grace():
    user = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        totp_enabled=False,
        mfa_locked_until=None,
        password_hash=None,
        role=SimpleNamespace(name="admin"),
    )
    tenant = SimpleNamespace(
        settings={
            "mfa_policy": "required_all",
            "mfa_enrollment_deadline_days": 0,
            "mfa_policy_enforced_at": datetime.utcnow().isoformat(),
        }
    )
    gate = evaluate_login_mfa_gate(user, tenant)
    assert gate["action"] == "setup"
    assert gate["mfa_setup_token"]


def test_sso_url_safety_rejects_private_and_non_allowlisted_hosts():
    with pytest.raises(UnsafeURLError):
        validate_sso_url("http://login.microsoftonline.com/common", provider="azure_ad")
    with pytest.raises(UnsafeURLError):
        validate_sso_url("https://127.0.0.1/oauth", provider="generic_oidc")
    with pytest.raises(UnsafeURLError):
        validate_sso_url("https://169.254.169.254/latest/meta-data", provider="okta")
    with pytest.raises(UnsafeURLError):
        validate_sso_url("https://8.8.8.8/oauth", provider="azure_ad")
    with pytest.raises(UnsafeURLError):
        validate_sso_url("https://8.8.8.8/oauth", provider="google")


def test_oidc_rejects_unsigned_or_forged_jwt():
    pem, jwk = _rsa_jwk()
    config = SimpleNamespace(
        provider_type="generic_oidc",
        client_id="client-123",
        jwks_uri="https://idp.example/jwks",
        authority_url="https://idp.example",
        tenant_domain=None,
        userinfo_endpoint=None,
    )
    forged = jose_jwt.encode(
        {
            "sub": "attacker",
            "email": "admin@example.com",
            "aud": "client-123",
            "iss": "https://idp.example",
            "exp": datetime.utcnow() + timedelta(minutes=5),
        },
        "wrong-secret",
        algorithm="HS256",
    )

    async def _run():
        with patch.object(
            SSOAuthService,
            "_oidc_metadata",
            return_value={"issuer": "https://idp.example", "jwks_uri": config.jwks_uri},
        ), patch(
            "app.services.sso_auth.safe_get",
            return_value=SimpleNamespace(status_code=200, json=lambda: {"keys": [jwk]}),
        ), patch(
            "app.services.sso_auth.validate_sso_url",
            side_effect=lambda url, provider=None: url,
        ):
            with pytest.raises(ValueError, match="algorithm|signature|JWT|verify"):
                await SSOAuthService.get_user_info(config, forged, token_response={"id_token": forged})

            other_pem, _ = _rsa_jwk()
            wrong_sig = jose_jwt.encode(
                {
                    "sub": "attacker",
                    "email": "admin@example.com",
                    "aud": "client-123",
                    "iss": "https://idp.example",
                    "exp": datetime.utcnow() + timedelta(minutes=5),
                },
                other_pem,
                algorithm="RS256",
                headers={"kid": "test-key"},
            )
            with pytest.raises(ValueError, match="signature"):
                await SSOAuthService.get_user_info(
                    config, wrong_sig, token_response={"id_token": wrong_sig}
                )

            valid = jose_jwt.encode(
                {
                    "sub": "user-1",
                    "email": "user@example.com",
                    "aud": "client-123",
                    "iss": "https://idp.example",
                    "exp": datetime.utcnow() + timedelta(minutes=5),
                },
                pem,
                algorithm="RS256",
                headers={"kid": "test-key"},
            )
            claims = await SSOAuthService._verified_oidc_claims(config, valid)
            assert claims["email"] == "user@example.com"

    asyncio.run(_run())


def test_find_or_create_user_rejects_inactive_external_id(monkeypatch):
    from sqlalchemy import JSON, create_engine
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.database import Base
    from app.models import Role, Tenant, User
    from app.models.tenant_sso_config import TenantSSOConfig

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [Tenant.__table__, Role.__table__, User.__table__, TenantSSOConfig.__table__]
    for table in tables:
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
    Base.metadata.create_all(bind=engine, tables=tables)
    db = sessionmaker(bind=engine)()
    tenant = Tenant(id=uuid.uuid4(), name="T", slug=f"t-{uuid.uuid4().hex[:8]}")
    role = Role(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name="viewer",
        permissions={},
        is_active=True,
    )
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email="disabled@example.com",
        password_hash=None,
        name="Disabled",
        role_id=role.id,
        is_active=False,
        external_id="ext-disabled",
        auth_provider="generic_oidc",
    )
    config = TenantSSOConfig(
        tenant_id=tenant.id,
        provider_type="generic_oidc",
        enabled=True,
        client_id="client",
        client_secret_encrypted="enc",
        auto_provision_enabled=False,
    )
    db.add_all([tenant, role, user, config])
    db.commit()

    with pytest.raises(ValueError, match="disabled"):
        SSOAuthService.find_or_create_user(
            db,
            {"sub": "ext-disabled", "email": "disabled@example.com", "name": "Disabled"},
            tenant.id,
            config,
        )
    db.close()
