"""Encrypt and decrypt tenant SMTP secrets at rest."""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from app.services.sso_encryption import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)

SMTP_SECRET_MASK = "********"


def encrypt_smtp_secret(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip() if isinstance(value, str) else value
    if not cleaned or cleaned == SMTP_SECRET_MASK:
        return value
    return encrypt_secret(cleaned)


def decrypt_smtp_secret(value: Optional[str]) -> Optional[str]:
    """Decrypt a stored SMTP secret, accepting legacy plaintext rows."""
    if not value:
        return value
    try:
        return decrypt_secret(value)
    except Exception:
        logger.debug("SMTP secret is not Fernet ciphertext; treating as legacy plaintext")
        return value


def encrypt_smtp_credentials(credentials: Any) -> Any:
    if not credentials:
        return credentials
    if isinstance(credentials, dict) and credentials.get("_encrypted"):
        return credentials
    payload = json.dumps(credentials, separators=(",", ":"), sort_keys=True)
    return {"_encrypted": encrypt_secret(payload)}


def decrypt_smtp_credentials(credentials: Any) -> Any:
    if not credentials:
        return credentials
    if isinstance(credentials, dict) and credentials.get("_encrypted"):
        try:
            return json.loads(decrypt_secret(credentials["_encrypted"]))
        except Exception:
            logger.warning("Failed to decrypt SMTP credentials")
            return None
    return credentials


def prepare_smtp_secret_updates(config_data: dict) -> dict:
    """Encrypt inbound SMTP secrets and drop masked placeholders."""
    data = dict(config_data)
    password = data.get("password")
    if password == SMTP_SECRET_MASK:
        data.pop("password", None)
    elif password:
        data["password"] = encrypt_smtp_secret(password)

    api_key = data.get("api_key")
    if api_key == SMTP_SECRET_MASK:
        data.pop("api_key", None)
    elif api_key:
        data["api_key"] = encrypt_smtp_secret(api_key)

    if "credentials" in data:
        data["credentials"] = encrypt_smtp_credentials(data.get("credentials"))
    return data
