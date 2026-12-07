"""Read-only composite inventory queries for the External API and MCP tools."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
import logging

from sqlalchemy import case, func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.models import Asset
from app.models.asset_interface import AssetInterface
from app.models.discovered_device import DeviceDiscoveryStatus, DiscoveredDevice
from app.models.security_zone import SecurityZone
from app.models.tenant import Tenant
from app.models.vulnerability import AssetVulnerability, Vulnerability
from app.services.inventory_search import clamp_search_limit, run_global_search
from app.services.tenant_features import is_iec62443_enabled

logger = logging.getLogger(__name__)

HIGH_RISK_THRESHOLD = 7.0
MAX_CONTEXT_INTERFACES = 20
MAX_CONTEXT_VULNS = 8
MAX_IMPACT_CHAINS = 8
MAX_COMPLIANCE_ITEMS = 20

OPEN_DISCOVERY_STATUSES = (
    DeviceDiscoveryStatus.DISCOVERED.value,
    DeviceDiscoveryStatus.MATCHED.value,
    DeviceDiscoveryStatus.CONFLICT.value,
)
DISCOVERY_STATUS_VALUES = {item.value for item in DeviceDiscoveryStatus}


class InventoryError(Exception):
    """Domain error mapped to HTTP / MCP tool errors."""

    def __init__(self, code: str, message: str, http_status: int = 404):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()


def _parse_uuid(value: Any, field: str) -> uuid.UUID:
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise InventoryError(
            "INVALID_INPUT",
            f"Invalid {field}: expected a UUID",
            http_status=400,
        ) from exc


def _get_tenant_asset(db: Session, tenant_id: uuid.UUID, asset_id: uuid.UUID) -> Asset:
    asset = (
        db.query(Asset)
        .options(
            selectinload(Asset.site),
            selectinload(Asset.asset_type),
            selectinload(Asset.status),
            selectinload(Asset.manufacturer),
            selectinload(Asset.location),
            selectinload(Asset.area),
        )
        .filter(
            Asset.id == asset_id,
            Asset.tenant_id == tenant_id,
            Asset.deleted_at.is_(None),
        )
        .first()
    )
    if not asset:
        raise InventoryError(
            "ASSET_NOT_FOUND",
            "Asset not found",
            http_status=404,
        )
    return asset


def search_inventory(
    db: Session,
    tenant_id: uuid.UUID,
    q: str,
    limit: int = 8,
) -> Dict[str, Any]:
    return run_global_search(
        db,
        tenant_id,
        q,
        clamp_search_limit(limit),
        include_sensitive_details=False,
    )


def get_asset_context(
    db: Session,
    tenant_id: uuid.UUID,
    asset_id: Any,
) -> Dict[str, Any]:
    asset = _get_tenant_asset(db, tenant_id, _parse_uuid(asset_id, "asset_id"))

    interfaces = (
        db.query(AssetInterface)
        .filter(
            AssetInterface.asset_id == asset.id,
            AssetInterface.tenant_id == tenant_id,
        )
        .limit(MAX_CONTEXT_INTERFACES)
        .all()
    )

    zones: List[Dict[str, Any]] = []
    try:
        from app.models.asset_zone_membership import AssetZoneMembership

        memberships = (
            db.query(AssetZoneMembership)
            .options(selectinload(AssetZoneMembership.security_zone))
            .filter(
                AssetZoneMembership.asset_id == asset.id,
                AssetZoneMembership.tenant_id == tenant_id,
                AssetZoneMembership.deleted_at.is_(None),
            )
            .limit(10)
            .all()
        )
        for membership in memberships:
            zone = membership.security_zone
            zones.append(
                {
                    "zone_id": str(membership.security_zone_id),
                    "name": zone.name if zone else None,
                    "role": membership.role,
                    "sl_target": membership.sl_target,
                }
            )
    except (ImportError, SQLAlchemyError):
        logger.exception("Asset zone membership lookup failed for asset %s", asset.id)
        zones = []

    if not zones and asset.security_zone_id:
        zones.append(
            {
                "zone_id": str(asset.security_zone_id),
                "name": asset.security_zone.name if asset.security_zone else None,
                "role": "primary",
                "sl_target": asset.security_level_target,
            }
        )

    vuln_filter = (
        AssetVulnerability.asset_id == asset.id,
        AssetVulnerability.tenant_id == tenant_id,
    )
    total = (
        db.query(func.count(AssetVulnerability.id)).filter(*vuln_filter).scalar() or 0
    )
    unreviewed = (
        db.query(func.count(AssetVulnerability.id))
        .filter(*vuln_filter, AssetVulnerability.status == "unreviewed")
        .scalar()
        or 0
    )
    vuln_rows = (
        db.query(AssetVulnerability)
        .outerjoin(Vulnerability, AssetVulnerability.vulnerability_id == Vulnerability.id)
        .options(selectinload(AssetVulnerability.vulnerability))
        .filter(*vuln_filter)
        .order_by(
            case((AssetVulnerability.status == "unreviewed", 0), else_=1),
            func.coalesce(Vulnerability.cvss_v3_score, -1).desc(),
        )
        .limit(MAX_CONTEXT_VULNS)
        .all()
    )
    top_vulns = [
        {
            "cve_id": row.vulnerability.cve_id if row.vulnerability else None,
            "title": row.vulnerability.title if row.vulnerability else None,
            "severity": row.vulnerability.severity if row.vulnerability else None,
            "cvss_v3_score": row.vulnerability.cvss_v3_score if row.vulnerability else None,
            "status": row.status,
        }
        for row in vuln_rows
    ]

    return {
        "id": str(asset.id),
        "name": asset.name,
        "tag": asset.tag,
        "serial_number": asset.serial_number,
        "model": asset.model,
        "firmware_version": asset.firmware_version,
        "description": asset.description,
        "site": {"id": str(asset.site_id), "name": asset.site.name if asset.site else None},
        "area": (
            {"id": str(asset.area_id), "name": asset.area.name}
            if asset.area_id and asset.area
            else None
        ),
        "location": (
            {"id": str(asset.location_id), "name": asset.location.name}
            if asset.location_id and asset.location
            else None
        ),
        "manufacturer": asset.manufacturer.name if asset.manufacturer else None,
        "asset_type": asset.asset_type.name if asset.asset_type else None,
        "status": asset.status.name if asset.status else None,
        "purdue_level": asset.purdue_level,
        "business_criticality": asset.business_criticality,
        "risk_score": asset.risk_score,
        "remote_access": asset.remote_access,
        "remote_access_type": asset.remote_access_type,
        "exposure_level": asset.exposure_level,
        "review_status": asset.review_status,
        "next_review_date": _iso(asset.next_review_date),
        "zones": zones,
        "interfaces": [
            {
                "id": str(iface.id),
                "name": iface.name,
                "type": iface.type,
                "ip_address": iface.ip_address,
                "mac_address": iface.mac_address,
                "vlan": iface.vlan,
            }
            for iface in interfaces
        ],
        "vulnerabilities": {
            "total": int(total),
            "unreviewed": int(unreviewed),
            "top": top_vulns,
        },
        "disclaimer": (
            "Industrace is a CMDB / assessment system, not a control-system "
            "interface and not an IEC 62443 certification."
        ),
    }


def list_high_risk(
    db: Session,
    tenant_id: uuid.UUID,
    limit: int = 10,
    site_id: Optional[Any] = None,
) -> Dict[str, Any]:
    limit = clamp_search_limit(limit)
    query = db.query(Asset).options(selectinload(Asset.site)).filter(
        Asset.tenant_id == tenant_id,
        Asset.deleted_at.is_(None),
        Asset.risk_score >= HIGH_RISK_THRESHOLD,
    )
    if site_id:
        query = query.filter(Asset.site_id == _parse_uuid(site_id, "site_id"))
    total = query.order_by(None).count()
    assets = query.order_by(Asset.risk_score.desc()).limit(limit).all()
    return {
        "threshold": HIGH_RISK_THRESHOLD,
        "count": int(total),
        "assets": [
            {
                "id": str(asset.id),
                "name": asset.name,
                "tag": asset.tag,
                "risk_score": asset.risk_score,
                "business_criticality": asset.business_criticality,
                "site_name": asset.site.name if asset.site else None,
            }
            for asset in assets
        ],
    }


def list_asset_vulnerabilities(
    db: Session,
    tenant_id: uuid.UUID,
    asset_id: Any,
    status: Optional[str] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    asset = _get_tenant_asset(db, tenant_id, _parse_uuid(asset_id, "asset_id"))
    limit = clamp_search_limit(limit)
    query = (
        db.query(AssetVulnerability)
        .options(selectinload(AssetVulnerability.vulnerability))
        .filter(
            AssetVulnerability.asset_id == asset.id,
            AssetVulnerability.tenant_id == tenant_id,
        )
    )
    if status:
        query = query.filter(AssetVulnerability.status == status)
    total = query.order_by(None).count()
    rows = (
        query.outerjoin(Vulnerability, AssetVulnerability.vulnerability_id == Vulnerability.id)
        .order_by(func.coalesce(Vulnerability.cvss_v3_score, -1).desc())
        .limit(limit)
        .all()
    )
    return {
        "asset_id": str(asset.id),
        "asset_name": asset.name,
        "count": int(total),
        "vulnerabilities": [
            {
                "id": str(row.id),
                "cve_id": row.vulnerability.cve_id if row.vulnerability else None,
                "title": row.vulnerability.title if row.vulnerability else None,
                "severity": row.vulnerability.severity if row.vulnerability else None,
                "cvss_v3_score": (
                    row.vulnerability.cvss_v3_score if row.vulnerability else None
                ),
                "status": row.status,
                "mitigation_notes": row.mitigation_notes,
                "detected_at": _iso(row.detected_at),
            }
            for row in rows
        ],
    }


def get_zone_compliance(
    db: Session,
    tenant_id: uuid.UUID,
    zone_id: Any,
) -> Dict[str, Any]:
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not is_iec62443_enabled(tenant):
        raise InventoryError(
            "FEATURE_DISABLED",
            "The ISA/IEC 62443 module is not enabled for this tenant",
            http_status=403,
        )

    parsed_id = _parse_uuid(zone_id, "zone_id")
    zone = (
        db.query(SecurityZone)
        .filter(
            SecurityZone.id == parsed_id,
            SecurityZone.tenant_id == tenant_id,
            SecurityZone.deleted_at.is_(None),
        )
        .first()
    )
    if not zone:
        raise InventoryError("ZONE_NOT_FOUND", "Security zone not found", http_status=404)

    from app.services.isa62443_compliance_engine import ISA62443ComplianceEngine

    analysis = ISA62443ComplianceEngine.get_compliance_gap_analysis(db, str(zone.id))
    analysis["non_compliant_requirements"] = (
        analysis.get("non_compliant_requirements") or []
    )[:MAX_COMPLIANCE_ITEMS]
    analysis["missing_requirements"] = (
        analysis.get("missing_requirements") or []
    )[:MAX_COMPLIANCE_ITEMS]
    analysis["disclaimer"] = (
        "Gap analysis is an assessment aid, not an IEC 62443 certification."
    )
    return analysis


def list_discovered_devices(
    db: Session,
    tenant_id: uuid.UUID,
    status: Optional[str] = None,
    probe_id: Optional[Any] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    limit = clamp_search_limit(limit)
    if status is not None and status not in DISCOVERY_STATUS_VALUES:
        raise InventoryError(
            "INVALID_INPUT",
            f"Invalid status: {status}",
            http_status=400,
        )
    query = db.query(DiscoveredDevice).filter(DiscoveredDevice.tenant_id == tenant_id)
    if status:
        query = query.filter(DiscoveredDevice.status == status)
    else:
        query = query.filter(DiscoveredDevice.status.in_(OPEN_DISCOVERY_STATUSES))
    if probe_id:
        query = query.filter(
            DiscoveredDevice.probe_id == _parse_uuid(probe_id, "probe_id")
        )
    devices = query.order_by(DiscoveredDevice.last_seen.desc()).limit(limit).all()
    return {
        "count": len(devices),
        "devices": [
            {
                "id": str(device.id),
                "mac_address": device.mac_address,
                "ip_addresses": device.ip_addresses or [],
                "hostname": device.hostname,
                "vendor": device.vendor,
                "status": (
                    device.status.value
                    if hasattr(device.status, "value")
                    else device.status
                ),
                "site_id": str(device.site_id),
                "probe_id": str(device.probe_id),
                "matched_asset_id": (
                    str(device.matched_asset_id) if device.matched_asset_id else None
                ),
                "last_seen": _iso(device.last_seen),
            }
            for device in devices
        ],
    }


def get_impact(
    db: Session,
    tenant_id: uuid.UUID,
    asset_id: Any,
    max_depth: int = 4,
) -> Dict[str, Any]:
    asset = _get_tenant_asset(db, tenant_id, _parse_uuid(asset_id, "asset_id"))
    depth = max(1, min(int(max_depth or 4), 5))
    from app.services.risk_propagation import RiskPropagationService

    try:
        analysis = RiskPropagationService.calculate_impact_analysis(
            db, asset.id, tenant_id, max_depth=depth
        )
    except ValueError as exc:
        raise InventoryError("ASSET_NOT_FOUND", str(exc), http_status=404) from exc

    chains = analysis.get("dependency_chains") or []
    trimmed = []
    for chain in chains[:MAX_IMPACT_CHAINS]:
        items = chain.get("chain") or []
        trimmed.append(
            {
                "total_depth": chain.get("total_depth"),
                "max_criticality": chain.get("max_criticality"),
                "affected_assets_count": chain.get("affected_assets_count"),
                "chain": items[:10],
            }
        )
    analysis["dependency_chains"] = trimmed
    analysis["asset_id"] = str(asset.id)
    analysis["asset_name"] = asset.name
    return analysis


def tenant_overview(db: Session, tenant_id: uuid.UUID) -> Dict[str, Any]:
    now = datetime.utcnow()
    base = db.query(Asset).filter(
        Asset.tenant_id == tenant_id, Asset.deleted_at.is_(None)
    )
    total_assets = base.with_entities(func.count(Asset.id)).scalar() or 0
    high_risk = (
        base.filter(Asset.risk_score >= HIGH_RISK_THRESHOLD)
        .with_entities(func.count(Asset.id))
        .scalar()
        or 0
    )
    overdue_reviews = (
        base.filter(Asset.next_review_date.isnot(None), Asset.next_review_date < now)
        .with_entities(func.count(Asset.id))
        .scalar()
        or 0
    )
    unreviewed_vulns = (
        db.query(func.count(AssetVulnerability.id))
        .filter(
            AssetVulnerability.tenant_id == tenant_id,
            AssetVulnerability.status == "unreviewed",
        )
        .scalar()
        or 0
    )
    open_devices = (
        db.query(func.count(DiscoveredDevice.id))
        .filter(
            DiscoveredDevice.tenant_id == tenant_id,
            DiscoveredDevice.status.in_(OPEN_DISCOVERY_STATUSES),
        )
        .scalar()
        or 0
    )

    probes: Dict[str, Any] = {}
    try:
        from app.services.network_probe_service import NetworkProbeService

        probes = NetworkProbeService.get_tenant_probes_overview(db, tenant_id)
        probes.pop("total_transmissions", None)
    except Exception:
        probes = {}

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    return {
        "tenant_name": tenant.name if tenant else None,
        "total_assets": int(total_assets),
        "high_risk_assets": int(high_risk),
        "high_risk_threshold": HIGH_RISK_THRESHOLD,
        "overdue_reviews": int(overdue_reviews),
        "unreviewed_vulnerabilities": int(unreviewed_vulns),
        "open_discovered_devices": int(open_devices),
        "probes": probes,
        "iec62443_enabled": is_iec62443_enabled(tenant),
        "disclaimer": (
            "Read-only CMDB snapshot. Not a live view of the process network "
            "and not an IEC 62443 certification."
        ),
    }
