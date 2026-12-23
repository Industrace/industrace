"""Validate that foreign keys exist and belong to the caller tenant."""
from typing import Optional
import uuid

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.errors.error_codes import ErrorCode
from app.errors.exceptions import ErrorCodeException
from app.models.area import Area
from app.models.asset import Asset
from app.models.asset_interface import AssetInterface
from app.models.asset_status import AssetStatus
from app.models.asset_type import AssetType
from app.models.conduit import Conduit
from app.models.location import Location
from app.models.manufacturer import Manufacturer
from app.models.security_capability import SecurityCapability
from app.models.security_zone import SecurityZone
from app.models.site import Site
from app.models.sr_assessment import SRAssessment


def _invalid(detail: str) -> None:
    raise ErrorCodeException(
        status_code=400,
        error_code=ErrorCode.INVALID_INPUT,
        detail=detail,
    )


def require_site(db: Session, tenant_id: uuid.UUID, site_id: Optional[uuid.UUID]) -> Optional[Site]:
    if site_id is None:
        return None
    site = (
        db.query(Site)
        .filter(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at == None)
        .first()
    )
    if not site:
        _invalid("site_id does not belong to this tenant")
    return site


def require_area(
    db: Session,
    tenant_id: uuid.UUID,
    area_id: Optional[uuid.UUID],
    site_id: Optional[uuid.UUID] = None,
) -> Optional[Area]:
    if area_id is None:
        return None
    query = db.query(Area).filter(
        Area.id == area_id, Area.tenant_id == tenant_id, Area.deleted_at == None
    )
    if site_id is not None:
        query = query.filter(Area.site_id == site_id)
    area = query.first()
    if not area:
        _invalid("area_id does not belong to this tenant")
    return area


def require_location(
    db: Session,
    tenant_id: uuid.UUID,
    location_id: Optional[uuid.UUID],
    site_id: Optional[uuid.UUID] = None,
) -> Optional[Location]:
    if location_id is None:
        return None
    query = db.query(Location).filter(
        Location.id == location_id,
        Location.tenant_id == tenant_id,
        Location.deleted_at == None,
    )
    if site_id is not None:
        query = query.filter(Location.site_id == site_id)
    location = query.first()
    if not location:
        _invalid("location_id does not belong to this tenant")
    return location


def require_asset_type(
    db: Session, tenant_id: uuid.UUID, asset_type_id: Optional[uuid.UUID]
) -> Optional[AssetType]:
    if asset_type_id is None:
        return None
    asset_type = (
        db.query(AssetType)
        .filter(
            AssetType.id == asset_type_id,
            or_(AssetType.tenant_id == tenant_id, AssetType.tenant_id.is_(None)),
        )
        .first()
    )
    if not asset_type:
        _invalid("asset_type_id is not available in this tenant")
    return asset_type


def require_asset_status(
    db: Session, tenant_id: uuid.UUID, status_id: Optional[uuid.UUID]
) -> Optional[AssetStatus]:
    if status_id is None:
        return None
    asset_status = (
        db.query(AssetStatus)
        .filter(
            AssetStatus.id == status_id,
            or_(AssetStatus.tenant_id == tenant_id, AssetStatus.tenant_id.is_(None)),
        )
        .first()
    )
    if not asset_status:
        _invalid("status_id is not available in this tenant")
    return asset_status


def require_manufacturer(
    db: Session, tenant_id: uuid.UUID, manufacturer_id: Optional[uuid.UUID]
) -> Optional[Manufacturer]:
    if manufacturer_id is None:
        return None
    manufacturer = (
        db.query(Manufacturer)
        .filter(
            Manufacturer.id == manufacturer_id,
            Manufacturer.tenant_id == tenant_id,
            Manufacturer.deleted_at == None,
        )
        .first()
    )
    if not manufacturer:
        _invalid("manufacturer_id does not belong to this tenant")
    return manufacturer


def require_security_zone(
    db: Session, tenant_id: uuid.UUID, security_zone_id: Optional[uuid.UUID]
) -> Optional[SecurityZone]:
    if security_zone_id is None:
        return None
    zone = (
        db.query(SecurityZone)
        .filter(
            SecurityZone.id == security_zone_id,
            SecurityZone.tenant_id == tenant_id,
            SecurityZone.deleted_at.is_(None),
        )
        .first()
    )
    if not zone:
        _invalid("security_zone_id does not belong to this tenant")
    return zone


def require_asset(
    db: Session, tenant_id: uuid.UUID, asset_id: Optional[uuid.UUID]
) -> Optional[Asset]:
    if asset_id is None:
        return None
    asset = (
        db.query(Asset)
        .filter(
            Asset.id == asset_id,
            Asset.tenant_id == tenant_id,
            Asset.deleted_at == None,
        )
        .first()
    )
    if not asset:
        _invalid("asset_id does not belong to this tenant")
    return asset


def require_interface(
    db: Session,
    tenant_id: uuid.UUID,
    interface_id: Optional[uuid.UUID],
    asset_id: Optional[uuid.UUID] = None,
) -> Optional[AssetInterface]:
    if interface_id is None:
        return None
    query = db.query(AssetInterface).filter(
        AssetInterface.id == interface_id,
        AssetInterface.tenant_id == tenant_id,
    )
    if asset_id is not None:
        query = query.filter(AssetInterface.asset_id == asset_id)
    interface = query.first()
    if not interface:
        _invalid("interface_id does not belong to this tenant")
    return interface


def require_conduit(
    db: Session, tenant_id: uuid.UUID, conduit_id: Optional[uuid.UUID]
) -> Optional[Conduit]:
    if conduit_id is None:
        return None
    conduit = (
        db.query(Conduit)
        .filter(
            Conduit.id == conduit_id,
            Conduit.tenant_id == tenant_id,
            Conduit.deleted_at.is_(None),
        )
        .first()
    )
    if not conduit:
        _invalid("conduit_id does not belong to this tenant")
    return conduit


def require_capability(
    db: Session, capability_id: Optional[uuid.UUID]
) -> Optional[SecurityCapability]:
    if capability_id is None:
        return None
    capability = (
        db.query(SecurityCapability)
        .filter(SecurityCapability.id == capability_id)
        .first()
    )
    if not capability:
        _invalid("capability_id is not available")
    return capability


def require_sr_assessment(
    db: Session, tenant_id: uuid.UUID, sr_assessment_id: Optional[uuid.UUID]
) -> Optional[SRAssessment]:
    if sr_assessment_id is None:
        return None
    assessment = (
        db.query(SRAssessment)
        .filter(
            SRAssessment.id == sr_assessment_id,
            SRAssessment.tenant_id == tenant_id,
        )
        .first()
    )
    if not assessment:
        _invalid("sr_assessment_id does not belong to this tenant")
    return assessment


def validate_evidence_foreign_keys(
    db: Session, tenant_id: uuid.UUID, data: dict
) -> None:
    if "asset_id" in data:
        require_asset(db, tenant_id, data.get("asset_id"))
    if "zone_id" in data:
        require_security_zone(db, tenant_id, data.get("zone_id"))
    if "conduit_id" in data:
        require_conduit(db, tenant_id, data.get("conduit_id"))
    if "capability_id" in data:
        require_capability(db, data.get("capability_id"))
    if "sr_assessment_id" in data:
        require_sr_assessment(db, tenant_id, data.get("sr_assessment_id"))


def validate_asset_foreign_keys(
    db: Session,
    tenant_id: uuid.UUID,
    data: dict,
    *,
    current_site_id: Optional[uuid.UUID] = None,
) -> None:
    site_id = data["site_id"] if "site_id" in data else current_site_id
    if "site_id" in data:
        require_site(db, tenant_id, data.get("site_id"))
    if "asset_type_id" in data:
        require_asset_type(db, tenant_id, data.get("asset_type_id"))
    if "status_id" in data:
        require_asset_status(db, tenant_id, data.get("status_id"))
    if "location_id" in data:
        require_location(db, tenant_id, data.get("location_id"), site_id=site_id)
    if "area_id" in data:
        require_area(db, tenant_id, data.get("area_id"), site_id=site_id)
    if "manufacturer_id" in data:
        require_manufacturer(db, tenant_id, data.get("manufacturer_id"))
    if "security_zone_id" in data:
        require_security_zone(db, tenant_id, data.get("security_zone_id"))


def validate_location_foreign_keys(
    db: Session,
    tenant_id: uuid.UUID,
    data: dict,
    *,
    current_site_id: Optional[uuid.UUID] = None,
    current_area_id: Optional[uuid.UUID] = None,
) -> None:
    site_id = data["site_id"] if "site_id" in data else current_site_id
    if "site_id" in data:
        require_site(db, tenant_id, data.get("site_id"))
    area_id = data["area_id"] if "area_id" in data else current_area_id
    if "area_id" in data or ("site_id" in data and area_id is not None):
        require_area(db, tenant_id, area_id, site_id=site_id)


def validate_area_foreign_keys(db: Session, tenant_id: uuid.UUID, data: dict) -> None:
    if "site_id" in data:
        require_site(db, tenant_id, data.get("site_id"))


def validate_site_foreign_keys(
    db: Session,
    tenant_id: uuid.UUID,
    data: dict,
    *,
    site_id: Optional[uuid.UUID] = None,
) -> None:
    if "parent_id" not in data:
        return
    parent_id = data.get("parent_id")
    if parent_id is None:
        return
    if site_id is not None and parent_id == site_id:
        _invalid("parent_id cannot reference the same site")
    require_site(db, tenant_id, parent_id)


def validate_security_zone_foreign_keys(
    db: Session, tenant_id: uuid.UUID, data: dict
) -> None:
    if "site_id" in data:
        require_site(db, tenant_id, data.get("site_id"))


def validate_connection_foreign_keys(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    url_asset_id: Optional[uuid.UUID] = None,
    parent_asset_id: Optional[uuid.UUID] = None,
    child_asset_id: Optional[uuid.UUID] = None,
    local_interface_id: Optional[uuid.UUID] = None,
    remote_interface_id: Optional[uuid.UUID] = None,
) -> None:
    if url_asset_id is not None:
        require_asset(db, tenant_id, url_asset_id)
    parent = require_asset(db, tenant_id, parent_asset_id) if parent_asset_id else None
    child = require_asset(db, tenant_id, child_asset_id) if child_asset_id else None
    local_iface = require_interface(
        db,
        tenant_id,
        local_interface_id,
        asset_id=parent.id if parent else url_asset_id,
    )
    remote_iface = require_interface(
        db,
        tenant_id,
        remote_interface_id,
        asset_id=child.id if child else None,
    )
    if local_iface and url_asset_id and parent is None and local_iface.asset_id != url_asset_id:
        _invalid("local_interface_id does not belong to this asset")
    if remote_iface and child is None:
        require_asset(db, tenant_id, remote_iface.asset_id)
