"""Correct IEC 62443-3-3 SR 4.2, SR 4.3, and SR 1.10 rows on existing catalogs.

Called from the Alembic revision. Empty catalogs are left alone so the seed
that runs after migrations can insert the corrected rows.
"""
import logging
import uuid

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.init_data.init_security_requirements import SECURITY_REQUIREMENTS_DATA
from app.models.security_requirement import SecurityRequirement
from app.models.security_requirement_compliance import SecurityRequirementCompliance
from app.models.sr_assessment import SRAssessment

logger = logging.getLogger(__name__)

PARKED_SESSION_REQUIREMENT_ID = "OBSOLETE User session confidentiality"

LEGACY_CRYPTO_TITLE = "Use of cryptography"
LEGACY_SESSION_TITLE = "User session confidentiality"
LEGACY_BIOMETRIC_TITLE = "Authentication using biometrics"
PERSISTENCE_TITLE = "Information persistence"
AUTHENTICATOR_FEEDBACK_TITLE = "Authenticator feedback"

LEGACY_SESSION_ROW = {
    "requirement_id": "SR 4.3",
    "requirement_category": "SR",
    "title": LEGACY_SESSION_TITLE,
    "description": "The IACS shall protect user session confidentiality.",
    "requirement_text": (
        "The IACS shall protect the confidentiality of user sessions, "
        "including the ability to encrypt session data."
    ),
    "applies_to_zones": True,
    "applies_to_conduits": True,
    "applies_to_assets": False,
    "min_security_level": 2,
    "max_security_level": 4,
    "standard_version": "62443-3-3:2013",
    "section_reference": "SR 4.3",
}

LEGACY_SR_1_10_FIELDS = {
    "title": LEGACY_BIOMETRIC_TITLE,
    "description": "The IACS shall support biometric authentication.",
    "requirement_text": "The IACS shall support biometric authentication for users where appropriate.",
    "min_security_level": 3,
}


class SrCatalogStateError(RuntimeError):
    """The stored catalog is neither empty, already corrected, nor the known legacy pair."""


def _seed(requirement_id: str) -> dict:
    for row in SECURITY_REQUIREMENTS_DATA:
        if row["requirement_id"] == requirement_id:
            return row
    raise SrCatalogStateError(f"Seed is missing {requirement_id}")


def _get(db: Session, requirement_id: str):
    return (
        db.query(SecurityRequirement)
        .filter(SecurityRequirement.requirement_id == requirement_id)
        .one_or_none()
    )


def _linked_count(db: Session, sr_id) -> int:
    total = db.query(SRAssessment).filter(SRAssessment.sr_id == sr_id).count()
    # Use the session connection. Inspecting the engine opens another SQLite
    # transaction and rolls back rows that are not committed yet.
    table_names = set(inspect(db.connection()).get_table_names())
    if SecurityRequirementCompliance.__tablename__ in table_names:
        total += (
            db.query(SecurityRequirementCompliance)
            .filter(SecurityRequirementCompliance.requirement_id == sr_id)
            .count()
        )
    return total


def _delete_requirement(db: Session, row: SecurityRequirement) -> None:
    db.query(SecurityRequirement).filter(SecurityRequirement.id == row.id).delete(
        synchronize_session="fetch"
    )
    db.flush()


def _fr4_state(sr42, sr43) -> str:
    if sr42 is None and sr43 is None:
        return "empty"
    titles = (
        None if sr42 is None else sr42.title,
        None if sr43 is None else sr43.title,
    )
    if titles == (PERSISTENCE_TITLE, LEGACY_CRYPTO_TITLE):
        return "corrected"
    if titles == (LEGACY_CRYPTO_TITLE, LEGACY_SESSION_TITLE):
        return "legacy"
    raise SrCatalogStateError(
        "Unexpected FR 4 catalog state: "
        f"SR 4.2={titles[0]!r}, SR 4.3={titles[1]!r}"
    )


def _correct_fr4(db: Session) -> None:
    state = _fr4_state(_get(db, "SR 4.2"), _get(db, "SR 4.3"))
    if state in ("empty", "corrected"):
        return

    crypto = _get(db, "SR 4.2")
    session_row = _get(db, "SR 4.3")
    linked = _linked_count(db, session_row.id)
    if linked:
        logger.warning(
            "SR catalog: parked requirement %s (%s linked assessment or compliance "
            "record(s)) as %r",
            session_row.id,
            linked,
            PARKED_SESSION_REQUIREMENT_ID,
        )
        session_row.requirement_id = PARKED_SESSION_REQUIREMENT_ID
        db.flush()
    else:
        _delete_requirement(db, session_row)

    crypto.requirement_id = "SR 4.3"
    crypto.section_reference = "SR 4.3"
    db.flush()

    if _get(db, "SR 4.2") is None:
        db.add(SecurityRequirement(id=uuid.uuid4(), **_seed("SR 4.2")))
        db.flush()


def _correct_sr_1_10(db: Session) -> None:
    row = _get(db, "SR 1.10")
    if row is None or row.title == AUTHENTICATOR_FEEDBACK_TITLE:
        return
    if row.title != LEGACY_BIOMETRIC_TITLE:
        raise SrCatalogStateError(
            f"Unexpected SR 1.10 title: {row.title!r}"
        )
    linked = _linked_count(db, row.id)
    if linked:
        logger.warning(
            "SR catalog: left SR 1.10 %s as %r because it has %s linked "
            "assessment or compliance record(s)",
            row.id,
            row.title,
            linked,
        )
        return
    seed = _seed("SR 1.10")
    row.title = seed["title"]
    row.description = seed["description"]
    row.requirement_text = seed["requirement_text"]
    row.min_security_level = seed["min_security_level"]
    db.flush()


def correct_iec62443_sr_catalog(db: Session) -> None:
    """Move cryptography to SR 4.3, insert information persistence, fix SR 1.10."""
    _correct_fr4(db)
    _correct_sr_1_10(db)


def _revert_fr4(db: Session) -> None:
    state = _fr4_state(_get(db, "SR 4.2"), _get(db, "SR 4.3"))
    if state in ("empty", "legacy"):
        return

    persistence = _get(db, "SR 4.2")
    crypto = _get(db, "SR 4.3")
    if _linked_count(db, persistence.id) or _linked_count(db, crypto.id):
        raise SrCatalogStateError(
            "Cannot revert FR 4 catalog rows that already have assessments "
            "or compliance records"
        )

    _delete_requirement(db, persistence)
    crypto.requirement_id = "SR 4.2"
    crypto.section_reference = "SR 4.2"
    db.flush()

    parked = _get(db, PARKED_SESSION_REQUIREMENT_ID)
    if parked is not None:
        parked.requirement_id = "SR 4.3"
        parked.section_reference = "SR 4.3"
    elif _get(db, "SR 4.3") is None:
        db.add(SecurityRequirement(id=uuid.uuid4(), **LEGACY_SESSION_ROW))
    db.flush()


def _revert_sr_1_10(db: Session) -> None:
    row = _get(db, "SR 1.10")
    if row is None or row.title == LEGACY_BIOMETRIC_TITLE:
        return
    if row.title != AUTHENTICATOR_FEEDBACK_TITLE:
        raise SrCatalogStateError(
            f"Unexpected SR 1.10 title during revert: {row.title!r}"
        )
    if _linked_count(db, row.id):
        raise SrCatalogStateError(
            "Cannot revert SR 1.10 because it has assessments or compliance records"
        )
    for key, value in LEGACY_SR_1_10_FIELDS.items():
        setattr(row, key, value)
    db.flush()


def revert_iec62443_sr_catalog(db: Session) -> None:
    """Restore the pre-2.3.5 catalog shape so a downgrade matches the previous code."""
    _revert_fr4(db)
    _revert_sr_1_10(db)
