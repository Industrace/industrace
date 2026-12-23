import uuid
from fastapi import APIRouter, Depends, status, BackgroundTasks
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import TenantSMTPConfig, Tenant, User
from app.schemas.tenant_smtp_config import (
    TenantSMTPConfigRead,
    TenantSMTPConfigCreate,
    TenantSMTPConfigUpdate,
)
from app.services.auth import get_current_user
from app.services.rbac import require_section_access
from app.services.email_service import EmailConfig, EmailProvider, send_email
from app.services.smtp_secrets import (
    SMTP_SECRET_MASK,
    decrypt_smtp_credentials,
    decrypt_smtp_secret,
    prepare_smtp_secret_updates,
)
from app.services.outbound_hosts import (
    UnsafeOutboundHostError,
    validate_outbound_service_host,
    validate_outbound_service_port,
)
from app.errors.exceptions import ErrorCodeException
from app.errors.error_codes import ErrorCode
from pydantic import EmailStr
import logging

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/smtp-config",
    tags=["smtp-config"],
    dependencies=[Depends(require_section_access("notifications"))],
)


def _sanitize_smtp_config(config: TenantSMTPConfig) -> TenantSMTPConfigRead:
    payload = TenantSMTPConfigRead.model_validate(config).model_dump()
    if payload.get("password"):
        payload["password"] = SMTP_SECRET_MASK
    return TenantSMTPConfigRead(**payload)


@router.get("", response_model=TenantSMTPConfigRead)
def get_smtp_config(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    config = (
        db.query(TenantSMTPConfig)
        .filter(TenantSMTPConfig.tenant_id == current_user.tenant_id)
        .first()
    )
    if not config:
        raise ErrorCodeException(
            status_code=404, error_code=ErrorCode.SMTP_CONFIG_NOT_FOUND
        )
    return _sanitize_smtp_config(config)


@router.post("", response_model=TenantSMTPConfigRead)
def set_smtp_config(
    config_in: TenantSMTPConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        config = (
            db.query(TenantSMTPConfig)
            .filter(TenantSMTPConfig.tenant_id == current_user.tenant_id)
            .first()
        )
        
        config_data = prepare_smtp_secret_updates(config_in.model_dump(exclude_unset=True))
        if config_data.get("host"):
            try:
                config_data["host"] = validate_outbound_service_host(config_data["host"])
                if "port" in config_data:
                    config_data["port"] = validate_outbound_service_port(
                        config_data.get("port"), 587
                    )
            except UnsafeOutboundHostError:
                raise ErrorCodeException(
                    status_code=400,
                    error_code=ErrorCode.INVALID_INPUT,
                    detail="SMTP destination is not allowed.",
                )
        
        if config:
            # Update existing config
            for field, value in config_data.items():
                if hasattr(config, field):
                    setattr(config, field, value)
        else:
            # Create new config
            config = TenantSMTPConfig(
                tenant_id=current_user.tenant_id,
                **config_data
            )
            db.add(config)
        
        db.commit()
        db.refresh(config)
        return _sanitize_smtp_config(config)
    except ErrorCodeException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error saving SMTP config: {e}", exc_info=True)
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.SMTP_CONFIG_NOT_FOUND,
            detail="Error saving SMTP configuration.",
        )


@router.post("/test")
def test_smtp_config(
    config_data: TenantSMTPConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Test SMTP configuration.

    Prefer the persisted tenant config. Unsaved form values are accepted only
    after destination checks so the setup UI can still test before save.
    Internal RFC1918 relays are allowed; loopback, metadata, and link-local
    destinations are blocked. Connection errors are not echoed to the client.
    """
    persisted = (
        db.query(TenantSMTPConfig)
        .filter(TenantSMTPConfig.tenant_id == current_user.tenant_id)
        .first()
    )

    host = (config_data.host or "").strip() if config_data.host else ""
    use_persisted = bool(persisted and persisted.host) and (
        not host or host == (persisted.host or "").strip()
    )

    if use_persisted:
        source_host = persisted.host
        source_port = persisted.port
        email_config = EmailConfig(
            provider=EmailProvider(persisted.provider or "smtp"),
            api_key=decrypt_smtp_secret(persisted.api_key),
            domain=persisted.domain,
            region=persisted.region,
            from_email=persisted.from_email,
            credentials=decrypt_smtp_credentials(persisted.credentials),
            smtp_host=persisted.host,
            smtp_port=persisted.port,
            smtp_username=persisted.username,
            smtp_password=decrypt_smtp_secret(persisted.password),
            smtp_use_tls=persisted.use_tls,
        )
    elif host:
        source_host = host
        source_port = config_data.port
        email_config = EmailConfig(
            provider=EmailProvider(config_data.provider or "smtp"),
            smtp_host=config_data.host,
            smtp_port=config_data.port,
            smtp_username=config_data.username,
            smtp_password=config_data.password,
            smtp_use_tls=config_data.use_tls,
            from_email=config_data.from_email,
        )
    else:
        raise ErrorCodeException(
            status_code=404,
            error_code=ErrorCode.SMTP_CONFIG_NOT_FOUND,
            detail="No SMTP configuration found. Please save configuration first.",
        )

    try:
        safe_host = validate_outbound_service_host(source_host)
        safe_port = validate_outbound_service_port(source_port, 587)
    except UnsafeOutboundHostError:
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.INVALID_INPUT,
            detail="SMTP destination is not allowed.",
        )

    email_config.smtp_host = safe_host
    email_config.smtp_port = safe_port
    test_email = current_user.email

    try:
        success = send_email(
            test_email,
            "Test Email - Industrace",
            "This is a test email from Industrace notification system.",
            email_config,
        )
        if success:
            return {"detail": "Test email sent successfully", "email": test_email}
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.SMTP_SEND_ERROR,
            detail="Failed to send test email. Check SMTP configuration.",
        )
    except ErrorCodeException:
        raise
    except Exception as e:
        logger.error(f"SMTP test error: {e}", exc_info=True)
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.SMTP_SEND_ERROR,
            detail="SMTP test failed. Check SMTP configuration.",
        )
