"""
ICS Advisory Project feed.

Parses the CISA ICS Advisories CSV published by
https://github.com/icsadvprj/ICS-Advisory-Project and upserts one
vulnerability per CVE (or per advisory when no CVE is listed).
"""
from __future__ import annotations

import csv
import io
import logging
import re
import threading
import uuid
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import requests
from sqlalchemy.orm import Session

from app.models.vulnerability import Vulnerability
from app.schemas.vulnerability import VulnerabilityCreate
from app.services.url_safety import UnsafeURLError, safe_get, validate_ics_advisory_feed_url

logger = logging.getLogger(__name__)

ICS_ADVISORY_SOURCE = "ics-advisory"
ICS_ADVISORY_MASTER_CSV = (
    "https://raw.githubusercontent.com/icsadvprj/ICS-Advisory-Project/main/"
    "ICS-CERT_ADV/CISA_ICS_ADV_Master.csv"
)

_CVE_RE = re.compile(r"CVE-\d{4}-\d{4,11}", re.IGNORECASE)
_ADVISORY_RE = re.compile(r"\bICS[A-Z]{0,8}-\d{2}-\d{2,4}-\d{2,}\b", re.IGNORECASE)
_VERSION_TAIL = re.compile(
    r"\s+("
    r"(?:<=|>=|<|>|=)\s*v?\d+(?:\.\d+)*(?:\.x|\.\*)?"
    r"(?:\|(?:<=|>=|<|>|=)\s*v?\d+(?:\.\d+)*(?:\.x|\.\*)?)*"
    r"|"
    r"v?\d+\.\d+(?:\.\d+)*(?:\.x|\.\*)?"
    r")$",
    re.IGNORECASE,
)
_DATE_FORMATS = ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%Y/%m/%d")
_SEVERITY_MAP = {
    "critical": "critical",
    "crit": "critical",
    "high": "high",
    "medium": "medium",
    "med": "medium",
    "moderate": "medium",
    "low": "low",
    "none": "low",
    "info": "low",
    "informational": "low",
}


def resolve_ics_advisory_feed_url(feed_url: Optional[str]) -> str:
    """Map a repository, blob, or raw URL to a downloadable CSV URL."""
    url = (feed_url or "").strip()
    if not url:
        return ICS_ADVISORY_MASTER_CSV

    blob = re.match(
        r"https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)",
        url,
    )
    if blob:
        owner, repo, ref, path = blob.groups()
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"

    if url.lower().rstrip("/").endswith(".csv"):
        return url

    if "ics-advisory-project" in url.lower():
        return ICS_ADVISORY_MASTER_CSV

    return url


def fetch_ics_advisory_csv(feed_url: Optional[str]) -> str:
    url = resolve_ics_advisory_feed_url(feed_url)
    try:
        url = validate_ics_advisory_feed_url(url)
    except UnsafeURLError as exc:
        raise Exception(f"Unsafe ICS Advisory Project feed URL: {exc}") from exc

    try:
        response = safe_get(
            url,
            timeout=120,
            allow_http=False,
            headers={"User-Agent": "Industrace/vulnerability-feed"},
            validate=validate_ics_advisory_feed_url,
        )
        response.raise_for_status()
    except (requests.RequestException, UnsafeURLError) as exc:
        raise Exception(f"Failed to fetch ICS Advisory Project feed: {exc}") from exc

    response.encoding = response.encoding or "utf-8"
    return response.text


def parse_ics_advisory_csv(
    csv_text: str,
) -> Tuple[List[VulnerabilityCreate], int, List[str]]:
    """
    Parse an ICS Advisory Project CSV.

    Returns merged vulnerability records, the number of row errors, and up to
    ten error messages.
    """
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    fieldnames = {(name or "").strip() for name in (reader.fieldnames or [])}
    if "CVE_Number" not in fieldnames and "ICS-CERT_Number" not in fieldnames:
        raise ValueError(
            "CSV is not an ICS Advisory Project file: "
            "missing CVE_Number and ICS-CERT_Number columns"
        )

    merged: Dict[str, VulnerabilityCreate] = {}
    error_count = 0
    errors: List[str] = []

    for line_no, raw_row in enumerate(reader, start=2):
        try:
            row = {
                (key or "").strip(): (value or "").strip()
                for key, value in raw_row.items()
                if key
            }
            for record in _records_from_row(row):
                key = record.cve_id or f"adv:{record.advisory_id}"
                current = merged.get(key)
                merged[key] = record if current is None else _merge_records(current, record)
        except Exception as exc:
            error_count += 1
            if len(errors) < 10:
                errors.append(f"Row {line_no}: {exc}")

    return list(merged.values()), error_count, errors


def store_ics_advisory_csv(
    db: Session,
    csv_text: str,
    tenant_id: Optional[uuid.UUID] = None,
    auto_match: bool = True,
    tenant_scoped: bool = False,
) -> Dict[str, Any]:
    """
    Persist parsed ICS Advisory rows.

    tenant_scoped=False writes the shared catalog (official feed). Existing rows
    whose source is not ics-advisory, including NVD, are left unchanged.
    tenant_scoped=True writes only rows owned by tenant_id and never reads or
    updates the shared catalog. tenant_id is still the tenant to auto-match.
    """
    if tenant_scoped and tenant_id is None:
        raise ValueError("Tenant-scoped ICS Advisory import requires a tenant")

    records, error_count, errors = parse_ics_advisory_csv(csv_text)
    touched_ids = _upsert_records(
        db,
        records,
        owner_tenant_id=tenant_id if tenant_scoped else None,
    )
    if auto_match and touched_ids and tenant_id:
        _schedule_auto_match(touched_ids, tenant_id)

    return {
        "status": "success" if error_count == 0 else "partial",
        "synced_count": len(touched_ids),
        "error_count": error_count,
        "errors": errors,
        "synced_at": datetime.now(),
    }


def sync_ics_advisory_feed(
    db: Session,
    feed_url: Optional[str],
    tenant_id: Optional[uuid.UUID] = None,
    auto_match: bool = True,
    tenant_scoped: bool = False,
) -> Dict[str, Any]:
    return store_ics_advisory_csv(
        db,
        fetch_ics_advisory_csv(feed_url),
        tenant_id,
        auto_match,
        tenant_scoped=tenant_scoped,
    )


def _records_from_row(row: Dict[str, str]) -> List[VulnerabilityCreate]:
    advisory_id = _extract_advisory_id(row.get("ICS-CERT_Number"))
    title_text = row.get("ICS-CERT_Advisory_Title") or ""
    vendor = row.get("Vendor") or ""
    product = row.get("Product") or ""
    products_affected = row.get("Products_Affected") or ""
    cves = _extract_cves(row.get("CVE_Number"))
    cvss = _parse_cvss(row.get("Cumulative_CVSS"))
    severity = _parse_severity(row.get("CVSS_Severity"), cvss)
    published = _parse_date(row.get("Original_Release_Date"))
    modified = _parse_date(row.get("Last_Updated"))
    manufacturers, products, versions = _affected_fields(vendor, product, products_affected)
    source_url = _cisa_advisory_url(advisory_id)
    references = [source_url] if source_url else None
    description = _build_description(
        title_text,
        advisory_id,
        vendor,
        product,
        products_affected,
        row.get("CWE_Number"),
        row.get("Critical_Infrastructure_Sector"),
        row.get("Product_Distribution"),
        row.get("Company_Headquarters"),
        cvss,
    )

    if not cves and not advisory_id and not title_text:
        raise ValueError("row has no CVE, advisory id, or title")

    identities = cves or [None]
    records = []
    for cve_id in identities:
        if cve_id:
            title = f"{cve_id}: {title_text}" if title_text else cve_id
        else:
            title = title_text or advisory_id or "ICS Advisory"
        records.append(
            VulnerabilityCreate(
                cve_id=cve_id,
                advisory_id=advisory_id,
                title=title[:500],
                description=description or title[:500],
                cvss_v3_score=cvss,
                severity=severity,
                affected_manufacturers=manufacturers,
                affected_products=products,
                affected_versions=versions,
                published_date=published,
                modified_date=modified,
                references=references,
                vendor_advisory_url=source_url,
                source=ICS_ADVISORY_SOURCE,
                source_url=source_url,
            )
        )
    return records


def _upsert_records(
    db: Session,
    records: Sequence[VulnerabilityCreate],
    owner_tenant_id: Optional[uuid.UUID],
) -> List[uuid.UUID]:
    existing_by_cve = _load_by_cve(
        db, [record.cve_id for record in records if record.cve_id], owner_tenant_id
    )
    existing_by_advisory = _load_by_advisory(
        db,
        [record.advisory_id for record in records if record.advisory_id and not record.cve_id],
        owner_tenant_id,
    )

    touched: List[Vulnerability] = []
    for record in records:
        row = None
        if record.cve_id and record.cve_id in existing_by_cve:
            row = existing_by_cve[record.cve_id]
        elif (
            not record.cve_id
            and record.advisory_id
            and record.advisory_id in existing_by_advisory
        ):
            row = existing_by_advisory[record.advisory_id]

        if row is not None:
            if row.source != ICS_ADVISORY_SOURCE:
                continue
            _apply_ics_record(row, record)
            touched.append(row)
            continue

        new_row = Vulnerability(**record.model_dump())
        new_row.contributed_by_tenant_id = owner_tenant_id
        db.add(new_row)
        touched.append(new_row)
        if record.cve_id:
            existing_by_cve[record.cve_id] = new_row
        elif record.advisory_id:
            existing_by_advisory[record.advisory_id] = new_row

    try:
        db.flush()
        ids = [row.id for row in touched]
        db.commit()
    except Exception:
        db.rollback()
        raise
    return ids


def _apply_ics_record(row: Vulnerability, incoming: VulnerabilityCreate) -> None:
    """Update a row this feed already owns. Never called for NVD or other sources."""
    row.affected_manufacturers = _union(row.affected_manufacturers, incoming.affected_manufacturers)
    row.affected_products = _union(row.affected_products, incoming.affected_products)
    row.affected_versions = _union(row.affected_versions, incoming.affected_versions)
    row.references = _union(row.references, incoming.references)
    row.title = incoming.title
    row.description = incoming.description
    row.cvss_v3_score = incoming.cvss_v3_score
    row.severity = incoming.severity
    row.advisory_id = incoming.advisory_id
    row.vendor_advisory_url = incoming.vendor_advisory_url
    row.source_url = incoming.source_url
    row.published_date = incoming.published_date or row.published_date
    row.modified_date = incoming.modified_date


_match_thread_lock = threading.Lock()
_match_running = False
_MATCH_CHUNK = 25


def _schedule_auto_match(vulnerability_ids: Sequence[uuid.UUID], tenant_id: uuid.UUID) -> None:
    """Match one tenant in a single background thread. Overlapping syncs do not start another."""
    global _match_running
    ids = list(vulnerability_ids)
    if not ids or tenant_id is None:
        return

    with _match_thread_lock:
        if _match_running:
            logger.warning(
                "ICS Advisory auto-match already running; skipping %s vulnerabilities",
                len(ids),
            )
            return
        _match_running = True

    def _run() -> None:
        global _match_running
        from app.database import SessionLocal
        from app.services.vulnerability_matcher import VulnerabilityMatcher

        db = SessionLocal()
        try:
            for start in range(0, len(ids), _MATCH_CHUNK):
                for vulnerability_id in ids[start : start + _MATCH_CHUNK]:
                    try:
                        VulnerabilityMatcher.match_vulnerability_to_assets(
                            db,
                            vulnerability_id,
                            tenant_id,
                            min_confidence=0.6,
                        )
                    except Exception:
                        db.rollback()
                        logger.exception(
                            "ICS Advisory auto-match failed for vulnerability %s",
                            vulnerability_id,
                        )
                db.commit()
        finally:
            db.close()
            with _match_thread_lock:
                _match_running = False

    threading.Thread(target=_run, name="ics-advisory-auto-match", daemon=True).start()


def _owner_filter(owner_tenant_id: Optional[uuid.UUID]):
    if owner_tenant_id is None:
        return Vulnerability.contributed_by_tenant_id.is_(None)
    return Vulnerability.contributed_by_tenant_id == owner_tenant_id


def _load_by_cve(
    db: Session,
    cve_ids: Sequence[str],
    owner_tenant_id: Optional[uuid.UUID],
) -> Dict[str, Vulnerability]:
    found: Dict[str, Vulnerability] = {}
    owner = _owner_filter(owner_tenant_id)
    for chunk in _chunks(cve_ids, 500):
        rows = (
            db.query(Vulnerability)
            .filter(Vulnerability.cve_id.in_(chunk), owner)
            .all()
        )
        for row in rows:
            if row.cve_id:
                found[row.cve_id] = row
    return found


def _load_by_advisory(
    db: Session,
    advisory_ids: Sequence[str],
    owner_tenant_id: Optional[uuid.UUID],
) -> Dict[str, Vulnerability]:
    found: Dict[str, Vulnerability] = {}
    owner = _owner_filter(owner_tenant_id)
    for chunk in _chunks(advisory_ids, 500):
        rows = (
            db.query(Vulnerability)
            .filter(
                Vulnerability.cve_id.is_(None),
                Vulnerability.source == ICS_ADVISORY_SOURCE,
                Vulnerability.advisory_id.in_(chunk),
                owner,
            )
            .all()
        )
        for row in rows:
            if row.advisory_id:
                found[row.advisory_id] = row
    return found


def _merge_records(current: VulnerabilityCreate, incoming: VulnerabilityCreate) -> VulnerabilityCreate:
    current_stamp = current.modified_date or current.published_date or datetime.min
    incoming_stamp = incoming.modified_date or incoming.published_date or datetime.min
    primary = incoming if incoming_stamp >= current_stamp else current
    secondary = current if primary is incoming else incoming
    published_dates = [value for value in (current.published_date, incoming.published_date) if value]
    modified_dates = [value for value in (current.modified_date, incoming.modified_date) if value]
    return primary.model_copy(
        update={
            "cvss_v3_score": primary.cvss_v3_score if primary.cvss_v3_score is not None else secondary.cvss_v3_score,
            "severity": primary.severity or secondary.severity,
            "advisory_id": primary.advisory_id or secondary.advisory_id,
            "description": primary.description or secondary.description,
            "affected_manufacturers": _union(current.affected_manufacturers, incoming.affected_manufacturers),
            "affected_products": _union(current.affected_products, incoming.affected_products),
            "affected_versions": _union(current.affected_versions, incoming.affected_versions),
            "references": _union(current.references, incoming.references),
            "published_date": min(published_dates) if published_dates else None,
            "modified_date": max(modified_dates) if modified_dates else None,
            "vendor_advisory_url": primary.vendor_advisory_url or secondary.vendor_advisory_url,
            "source_url": primary.source_url or secondary.source_url,
        }
    )


def _affected_fields(
    vendor: str,
    product: str,
    products_affected: str,
) -> Tuple[Optional[List[str]], Optional[List[str]], Optional[List[str]]]:
    manufacturers = _union([vendor] if vendor else None, None)
    products: List[str] = []
    versions: List[str] = []
    if product:
        products.append(product)

    for segment in _split_products(products_affected):
        name, version = _split_product_version(segment)
        if name:
            products.append(name)
        if version:
            versions.append(version)

    return manufacturers, _union(products, None), _union(versions, None)


def _split_products(value: str) -> List[str]:
    if not value:
        return []
    if " | " in value:
        return [part.strip() for part in value.split(" | ") if part.strip()]
    return [value.strip()]


def _split_product_version(segment: str) -> Tuple[Optional[str], Optional[str]]:
    segment = segment.strip()
    if not segment:
        return None, None
    match = _VERSION_TAIL.search(segment)
    if match:
        version = match.group(1).replace("|", ",")
        name = segment[: match.start()].strip()
        return (name or None), version
    if re.match(r"^(<=|>=|<|>|=)", segment):
        return None, segment.replace("|", ",")
    return segment, None


def _build_description(
    title: str,
    advisory_id: Optional[str],
    vendor: str,
    product: str,
    products_affected: str,
    cwe: Optional[str],
    sector: Optional[str],
    distribution: Optional[str],
    headquarters: Optional[str],
    cvss: Optional[float],
) -> str:
    lines = []
    if title:
        lines.append(title)
    if advisory_id:
        lines.append(f"ICS Advisory: {advisory_id}")
    if vendor:
        lines.append(f"Vendor: {vendor}")
    if product:
        lines.append(f"Product: {product}")
    if products_affected:
        lines.append(f"Affected products: {products_affected}")
    if cwe:
        lines.append(f"CWE: {cwe}")
    if sector:
        lines.append(f"Critical infrastructure sector: {sector}")
    if distribution:
        lines.append(f"Product distribution: {distribution}")
    if headquarters:
        lines.append(f"Company headquarters: {headquarters}")
    if cvss is not None:
        lines.append(f"Cumulative CVSS (advisory): {cvss}")
    lines.append("Source: ICS Advisory Project (CISA ICS Advisories dataset).")
    return "\n".join(lines)


def _extract_cves(value: Optional[str]) -> List[str]:
    found: List[str] = []
    for match in _CVE_RE.findall(value or ""):
        cve = match.upper()
        if len(cve) <= 20 and cve not in found:
            found.append(cve)
    return found


def _extract_advisory_id(value: Optional[str]) -> Optional[str]:
    text = (value or "").strip()
    if not text:
        return None
    match = _ADVISORY_RE.search(text)
    if match:
        return match.group(0).upper()[:100]
    return text[:100]


def _cisa_advisory_url(advisory_id: Optional[str]) -> Optional[str]:
    if not advisory_id:
        return None
    slug = advisory_id.strip().lower()
    if slug.startswith("icsma"):
        return f"https://www.cisa.gov/news-events/ics-medical-advisories/{slug}"
    if slug.startswith("ics"):
        return f"https://www.cisa.gov/news-events/ics-advisories/{slug}"
    return None


def _parse_cvss(value: Optional[str]) -> Optional[float]:
    text = (value or "").strip().replace(",", ".")
    if not text or text.lower() in {"n/a", "na", "none", "-"}:
        return None
    try:
        score = float(text)
    except ValueError:
        return None
    if 0.0 <= score <= 10.0:
        return score
    return None


def _parse_severity(value: Optional[str], cvss: Optional[float]) -> Optional[str]:
    severity = _SEVERITY_MAP.get((value or "").strip().lower())
    if severity:
        return severity
    if cvss is None:
        return None
    if cvss >= 9.0:
        return "critical"
    if cvss >= 7.0:
        return "high"
    if cvss >= 4.0:
        return "medium"
    return "low"


def _parse_date(value: Optional[str]) -> Optional[datetime]:
    text = (value or "").strip()
    if not text:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _union(left: Optional[Iterable[str]], right: Optional[Iterable[str]]) -> Optional[List[str]]:
    seen: Dict[str, str] = {}
    for value in list(left or []) + list(right or []):
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        key = text.lower()
        if key not in seen:
            seen[key] = text
    return list(seen.values()) or None


def _chunks(values: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    unique: List[str] = []
    seen = set()
    for value in values:
        if value and value not in seen:
            seen.add(value)
            unique.append(value)
    for index in range(0, len(unique), size):
        yield unique[index : index + size]
