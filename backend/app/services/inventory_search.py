"""Tenant-scoped inventory search shared by the UI and the External / MCP APIs."""
from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, joinedload

from app.models import Asset, Contact, Location, Manufacturer, Site, Supplier
from app.models.area import Area
from app.models.security_zone import SecurityZone
from app.models.vulnerability import AssetVulnerability, Vulnerability
from app.crud.vulnerabilities import catalog_visibility_clause
from app.services.tenant_features import is_iec62443_enabled_for_tenant_id

CVE_QUERY_RE = re.compile(r"^cve-\d{4}-\d+", re.IGNORECASE)

MAX_LIMIT = 20
DEFAULT_LIMIT = 5


def sanitize_search_query(query: str, max_length: int = 100) -> str:
    """Sanitize a search string for ILIKE (limit length, escape LIKE wildcards)."""
    if len(query) > max_length:
        query = query[:max_length]
    query = query.replace("\\", "\\\\")
    query = query.replace("%", "\\%")
    query = query.replace("_", "\\_")
    return query


def clamp_search_limit(limit: Optional[int]) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(int(limit), MAX_LIMIT))


def run_global_search(
    db: Session,
    tenant_id: uuid.UUID,
    q: str,
    limit: int = DEFAULT_LIMIT,
    visible_types: Optional[set] = None,
    include_sensitive_details: bool = False,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Search tenant inventory. Returns {"results": [{id, type, title, desc, url}, ...]}.

    visible_types limits entity kinds (asset, contact, supplier, manufacturer,
    site, location, area, zone, cve). None keeps every kind.
    include_sensitive_details adds contact email and supplier VAT or email.
    """
    if not q or not q.strip():
        return {"results": []}

    def wants(kind: str) -> bool:
        return visible_types is None or kind in visible_types

    query = sanitize_search_query(q.strip().lower())
    limit = clamp_search_limit(limit)
    like = f"%{query}%"
    results: List[Dict[str, Any]] = []

    if wants("asset"):
        assets = (
            db.query(Asset)
            .join(Manufacturer, Asset.manufacturer_id == Manufacturer.id, isouter=True)
            .filter(
                and_(
                    Asset.tenant_id == tenant_id,
                    Asset.deleted_at.is_(None),
                    or_(
                        Asset.name.ilike(like),
                        Asset.tag.ilike(like),
                        Asset.serial_number.ilike(like),
                        Asset.model.ilike(like),
                        Manufacturer.name.ilike(like),
                    ),
                )
            )
            .limit(limit)
            .all()
        )
        for asset in assets:
            results.append(
                {
                    "id": str(asset.id),
                    "type": "asset",
                    "title": asset.name,
                    "desc": (
                        f"serial: {asset.serial_number}"
                        if asset.serial_number
                        else asset.tag
                    ),
                    "url": f"/assets/{asset.id}",
                }
            )

    if wants("contact"):
        contacts = (
            db.query(Contact)
            .filter(
                and_(
                    Contact.tenant_id == tenant_id,
                    Contact.deleted_at.is_(None),
                    or_(
                        Contact.first_name.ilike(like),
                        Contact.last_name.ilike(like),
                        Contact.email.ilike(like),
                        Contact.phone1.ilike(like),
                    ),
                )
            )
            .limit(limit)
            .all()
        )
        for contact in contacts:
            results.append(
                {
                    "id": str(contact.id),
                    "type": "contact",
                    "title": f"{contact.first_name} {contact.last_name}",
                    "desc": contact.email if include_sensitive_details else None,
                    "url": f"/contacts/{contact.id}",
                }
            )

    if wants("supplier"):
        suppliers = (
            db.query(Supplier)
            .filter(
                and_(
                    Supplier.tenant_id == tenant_id,
                    Supplier.deleted_at.is_(None),
                    or_(
                        Supplier.name.ilike(like),
                        Supplier.vat_number.ilike(like),
                        Supplier.email.ilike(like),
                    ),
                )
            )
            .limit(limit)
            .all()
        )
        for supplier in suppliers:
            if include_sensitive_details and supplier.vat_number:
                supplier_desc = f"P.IVA: {supplier.vat_number}"
            elif include_sensitive_details:
                supplier_desc = supplier.email
            else:
                supplier_desc = None
            results.append(
                {
                    "id": str(supplier.id),
                    "type": "supplier",
                    "title": supplier.name,
                    "desc": supplier_desc,
                    "url": f"/suppliers/{supplier.id}",
                }
            )

    if wants("manufacturer"):
        manufacturers = (
            db.query(Manufacturer)
            .filter(
                and_(
                    Manufacturer.tenant_id == tenant_id,
                    Manufacturer.deleted_at.is_(None),
                    or_(
                        Manufacturer.name.ilike(like),
                        Manufacturer.description.ilike(like),
                    ),
                )
            )
            .limit(limit)
            .all()
        )
        for manufacturer in manufacturers:
            results.append(
                {
                    "id": str(manufacturer.id),
                    "type": "manufacturer",
                    "title": manufacturer.name,
                    "desc": manufacturer.description,
                    "url": f"/manufacturers/{manufacturer.id}",
                }
            )

    if wants("site"):
        sites = (
            db.query(Site)
            .filter(
                and_(
                    Site.tenant_id == tenant_id,
                    Site.deleted_at.is_(None),
                    or_(
                        Site.name.ilike(like),
                        Site.code.ilike(like),
                        Site.address.ilike(like),
                    ),
                )
            )
            .limit(limit)
            .all()
        )
        for site in sites:
            results.append(
                {
                    "id": str(site.id),
                    "type": "site",
                    "title": site.name,
                    "desc": site.address,
                    "url": f"/sites/{site.id}",
                }
            )

    if wants("location"):
        locations = (
            db.query(Location)
            .options(joinedload(Location.area))
            .join(Area, Location.area_id == Area.id, isouter=True)
            .filter(
                and_(
                    Location.tenant_id == tenant_id,
                    Location.deleted_at.is_(None),
                    or_(
                        Location.name.ilike(like),
                        Location.code.ilike(like),
                        Area.name.ilike(like),
                        Area.code.ilike(like),
                    ),
                )
            )
            .limit(limit)
            .all()
        )
        for location in locations:
            area_name = location.area.name if location.area else None
            results.append(
                {
                    "id": str(location.id),
                    "type": "location",
                    "title": location.name,
                    "desc": area_name or location.code or "",
                    "url": f"/locations/{location.id}",
                }
            )

    if wants("area"):
        areas = (
            db.query(Area)
            .filter(
                and_(
                    Area.tenant_id == tenant_id,
                    Area.deleted_at.is_(None),
                    or_(Area.name.ilike(like), Area.code.ilike(like)),
                )
            )
            .limit(limit)
            .all()
        )
        for area in areas:
            results.append(
                {
                    "id": str(area.id),
                    "type": "area",
                    "title": area.name,
                    "desc": area.code,
                    "url": "/areas",
                }
            )

    if wants("zone") and is_iec62443_enabled_for_tenant_id(db, tenant_id):
        zones = (
            db.query(SecurityZone)
            .filter(
                and_(
                    SecurityZone.tenant_id == tenant_id,
                    SecurityZone.deleted_at.is_(None),
                    or_(
                        SecurityZone.name.ilike(like),
                        SecurityZone.description.ilike(like),
                        SecurityZone.zone_type.ilike(like),
                    ),
                )
            )
            .limit(limit)
            .all()
        )
        for zone in zones:
            results.append(
                {
                    "id": str(zone.id),
                    "type": "zone",
                    "title": zone.name,
                    "desc": zone.zone_type or zone.compliance_status,
                    "url": f"/security-zones/{zone.id}",
                }
            )

    if wants("cve"):
        vuln_filter = [
            AssetVulnerability.tenant_id == tenant_id,
            catalog_visibility_clause(db, tenant_id),
        ]
        if CVE_QUERY_RE.match(query):
            vuln_filter.append(Vulnerability.cve_id.ilike(like))
        else:
            vuln_filter.append(
                or_(
                    Vulnerability.cve_id.ilike(like),
                    Vulnerability.title.ilike(like),
                )
            )

        cves = (
            db.query(Vulnerability)
            .join(
                AssetVulnerability,
                AssetVulnerability.vulnerability_id == Vulnerability.id,
            )
            .filter(and_(*vuln_filter))
            .distinct()
            .limit(limit)
            .all()
        )
        for vuln in cves:
            results.append(
                {
                    "id": str(vuln.id),
                    "type": "cve",
                    "title": vuln.cve_id or vuln.title,
                    "desc": vuln.title,
                    "url": f"/vulnerabilities/{vuln.id}",
                }
            )

    return {"results": results}
