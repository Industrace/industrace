"""
API per la configurazione del server syslog esterno (inoltro audit log).
"""
import logging
from fastapi import APIRouter, Depends, status, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import TenantSyslogConfig, User
from app.schemas.tenant_syslog_config import (
    TenantSyslogConfigRead,
    TenantSyslogConfigCreate,
    TenantSyslogConfigUpdate,
)
from app.services.auth import get_current_user
from app.services.rbac import require_permission
from app.services.audit_decorator import audit_log_action
from app.errors.exceptions import ErrorCodeException
from app.errors.error_codes import ErrorCode
from app.services.syslog_forwarder import _format_bsd_message, _send_udp, _send_tcp
from app.services.outbound_hosts import (
    UnsafeOutboundHostError,
    validate_outbound_service_host,
    validate_outbound_service_port,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/syslog-config",
    tags=["syslog-config"],
)


@router.get("", response_model=TenantSyslogConfigRead)
def get_syslog_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    perm=Depends(require_permission("external_log", 1)),
):
    config = (
        db.query(TenantSyslogConfig)
        .filter(TenantSyslogConfig.tenant_id == current_user.tenant_id)
        .first()
    )
    if not config:
        raise ErrorCodeException(
            status_code=404, error_code=ErrorCode.SYSLOG_CONFIG_NOT_FOUND
        )
    return config


@router.get("/exists")
def syslog_config_exists(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    perm=Depends(require_permission("external_log", 1)),
):
    """Usato dal frontend per sapere se esiste una config (per mostrare lo stato nel tile)."""
    config = (
        db.query(TenantSyslogConfig)
        .filter(TenantSyslogConfig.tenant_id == current_user.tenant_id)
        .first()
    )
    return {"exists": config is not None, "enabled": config.enabled if config else False}


@router.post("", response_model=TenantSyslogConfigRead)
@router.put("", response_model=TenantSyslogConfigRead)
@audit_log_action("update", "TenantSyslogConfig", model_class=TenantSyslogConfig)
def set_syslog_config(
    config_in: TenantSyslogConfigCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    perm=Depends(require_permission("external_log", 2)),
):
    protocol = (config_in.protocol or "udp").lower()
    if protocol not in ("udp", "tcp"):
        protocol = "udp"
    facility = config_in.facility if config_in.facility is not None else 16
    facility = max(0, min(23, facility))

    safe_host = config_in.host
    safe_port = config_in.port or 514
    if safe_host:
        try:
            safe_host = validate_outbound_service_host(safe_host)
            safe_port = validate_outbound_service_port(safe_port, 514)
        except UnsafeOutboundHostError:
            raise ErrorCodeException(
                status_code=400,
                error_code=ErrorCode.INVALID_INPUT,
                detail="Syslog destination is not allowed.",
            )

    config = (
        db.query(TenantSyslogConfig)
        .filter(TenantSyslogConfig.tenant_id == current_user.tenant_id)
        .first()
    )

    data = {
        "host": safe_host,
        "port": safe_port,
        "protocol": protocol,
        "facility": facility,
        "enabled": config_in.enabled if config_in.enabled is not None else False,
    }

    if config:
        for key, value in data.items():
            setattr(config, key, value)
    else:
        config = TenantSyslogConfig(tenant_id=current_user.tenant_id, **data)
        db.add(config)

    try:
        db.commit()
        db.refresh(config)
        return config
    except Exception as e:
        db.rollback()
        logger.error("Error saving syslog config: %s", e, exc_info=True)
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.SYSLOG_CONFIG_SAVE_ERROR,
            detail="Error saving syslog configuration.",
        )


@router.patch("", response_model=TenantSyslogConfigRead)
@audit_log_action("update", "TenantSyslogConfig", model_class=TenantSyslogConfig)
def update_syslog_config(
    config_in: TenantSyslogConfigUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    perm=Depends(require_permission("external_log", 2)),
):
    config = (
        db.query(TenantSyslogConfig)
        .filter(TenantSyslogConfig.tenant_id == current_user.tenant_id)
        .first()
    )
    if not config:
        raise ErrorCodeException(
            status_code=404, error_code=ErrorCode.SYSLOG_CONFIG_NOT_FOUND
        )

    updates = config_in.model_dump(exclude_unset=True)
    if "protocol" in updates and updates["protocol"] not in ("udp", "tcp"):
        updates["protocol"] = "udp"
    if "facility" in updates:
        updates["facility"] = max(0, min(23, updates["facility"]))
    if updates.get("host"):
        try:
            updates["host"] = validate_outbound_service_host(updates["host"])
        except UnsafeOutboundHostError:
            raise ErrorCodeException(
                status_code=400,
                error_code=ErrorCode.INVALID_INPUT,
                detail="Syslog destination is not allowed.",
            )
    if "port" in updates and updates["port"] is not None:
        try:
            updates["port"] = validate_outbound_service_port(updates["port"], 514)
        except UnsafeOutboundHostError:
            raise ErrorCodeException(
                status_code=400,
                error_code=ErrorCode.INVALID_INPUT,
                detail="Syslog destination is not allowed.",
            )

    for key, value in updates.items():
        setattr(config, key, value)

    db.commit()
    db.refresh(config)
    return config


@router.post("/test")
def test_syslog_config(
    config_data: TenantSyslogConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    perm=Depends(require_permission("external_log", 2)),
):
    """
    Send a test message to the configured syslog collector.

    Internal RFC1918 collectors are allowed because on-prem syslog is a
    legitimate destination. Loopback, metadata, and link-local hosts are
    blocked. Prefer persisted config when the body host is empty or matches
    the saved host. Raw connection errors are not returned to the client.
    """
    persisted = (
        db.query(TenantSyslogConfig)
        .filter(TenantSyslogConfig.tenant_id == current_user.tenant_id)
        .first()
    )
    requested_host = (config_data.host or "").strip()
    use_persisted = bool(persisted and persisted.host) and (
        not requested_host or requested_host == (persisted.host or "").strip()
    )

    if use_persisted:
        host = persisted.host
        port = persisted.port or 514
        protocol = (persisted.protocol or "udp").lower()
        facility = persisted.facility if persisted.facility is not None else 16
    elif requested_host:
        host = requested_host
        port = config_data.port or 514
        protocol = (config_data.protocol or "udp").lower()
        facility = config_data.facility if config_data.facility is not None else 16
    else:
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.SYSLOG_CONFIG_NOT_FOUND,
            detail="Save the syslog configuration before testing, or provide a host.",
        )

    if protocol not in ("udp", "tcp"):
        protocol = "udp"
    facility = max(0, min(23, facility))

    try:
        host = validate_outbound_service_host(host)
        port = validate_outbound_service_port(port, 514)
    except UnsafeOutboundHostError:
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.INVALID_INPUT,
            detail="Syslog destination is not allowed.",
        )

    message = '{"test": true, "message": "Industrace syslog test", "source": "industrace-audit"}'
    data = _format_bsd_message(facility, "industrace-audit", message)

    try:
        if protocol == "tcp":
            _send_tcp(host, port, data)
        else:
            _send_udp(host, port, data)
        return {"detail": "Test message sent successfully", "host": host, "port": port}
    except Exception as e:
        logger.warning("Syslog test failed: %s", e)
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.SYSLOG_SEND_ERROR,
            detail="Unable to send the syslog test message.",
        )
