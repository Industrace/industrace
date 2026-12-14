"""Data correction for the IEC 62443-3-3 SR 4.2 / SR 4.3 / SR 1.10 catalog."""
import uuid

import pytest

from app.init_data.correct_iec62443_sr_catalog import (
    PARKED_SESSION_REQUIREMENT_ID,
    SrCatalogStateError,
    correct_iec62443_sr_catalog,
    revert_iec62443_sr_catalog,
)
from app.init_data.init_requirement_enhancements import init_requirement_enhancements
from app.models.requirement_enhancement import RequirementEnhancement
from app.models.security_requirement import SecurityRequirement
from app.models.sr_assessment import SRAssessment


def _add_sr(db, requirement_id, title, **overrides):
    fields = dict(
        id=uuid.uuid4(),
        requirement_id=requirement_id,
        requirement_category="SR",
        title=title,
        description=title,
        requirement_text=title,
        applies_to_zones=True,
        applies_to_conduits=False,
        applies_to_assets=False,
        min_security_level=2,
        max_security_level=4,
        standard_version="62443-3-3:2013",
        section_reference=requirement_id,
    )
    fields.update(overrides)
    row = SecurityRequirement(**fields)
    db.add(row)
    db.flush()
    return row


def _assess(db, tenant, sr):
    db.add(
        SRAssessment(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            sr_id=sr.id,
            object_type="zone",
            object_id=uuid.uuid4(),
            status="insufficient_info",
        )
    )
    db.flush()


def _legacy_fr4(db):
    crypto = _add_sr(
        db,
        "SR 4.2",
        "Use of cryptography",
        description="The IACS shall use cryptography appropriately.",
        applies_to_conduits=True,
        applies_to_assets=True,
    )
    session_row = _add_sr(db, "SR 4.3", "User session confidentiality")
    return crypto, session_row


def test_empty_catalog_is_left_alone(db_session):
    correct_iec62443_sr_catalog(db_session)
    assert db_session.query(SecurityRequirement).count() == 0


def test_legacy_fr4_without_assessments_moves_cryptography_row(db_session):
    crypto, session_row = _legacy_fr4(db_session)
    crypto_id = crypto.id
    session_id = session_row.id

    correct_iec62443_sr_catalog(db_session)

    moved = db_session.get(SecurityRequirement, crypto_id)
    assert moved.requirement_id == "SR 4.3"
    assert moved.section_reference == "SR 4.3"
    assert moved.title == "Use of cryptography"
    assert db_session.get(SecurityRequirement, session_id) is None
    persistence = (
        db_session.query(SecurityRequirement)
        .filter(SecurityRequirement.requirement_id == "SR 4.2")
        .one()
    )
    assert persistence.title == "Information persistence"
    assert persistence.applies_to_assets is True
    assert persistence.applies_to_conduits is False


def test_assessed_session_row_is_parked_and_keeps_assessments(db_session, tenant):
    crypto, session_row = _legacy_fr4(db_session)
    session_id = session_row.id
    _assess(db_session, tenant, session_row)

    correct_iec62443_sr_catalog(db_session)

    parked = db_session.get(SecurityRequirement, session_id)
    assert parked.requirement_id == PARKED_SESSION_REQUIREMENT_ID
    assert not parked.requirement_id.startswith("SR 4.3")
    assert parked.title == "User session confidentiality"
    assert (
        db_session.query(SRAssessment).filter(SRAssessment.sr_id == session_id).count()
        == 1
    )
    assert db_session.get(SecurityRequirement, crypto.id).requirement_id == "SR 4.3"


def test_sr_1_10_without_assessments_becomes_authenticator_feedback(db_session):
    row = _add_sr(
        db_session,
        "SR 1.10",
        "Authentication using biometrics",
        min_security_level=3,
    )
    correct_iec62443_sr_catalog(db_session)
    db_session.refresh(row)
    assert row.title == "Authenticator feedback"
    assert row.min_security_level == 1
    assert "obscure" in row.requirement_text


def test_assessed_sr_1_10_is_left_unchanged(db_session, tenant):
    row = _add_sr(db_session, "SR 1.10", "Authentication using biometrics", min_security_level=3)
    _assess(db_session, tenant, row)
    correct_iec62443_sr_catalog(db_session)
    db_session.refresh(row)
    assert row.title == "Authentication using biometrics"
    assert row.min_security_level == 3


def test_unexpected_fr4_titles_raise(db_session):
    _add_sr(db_session, "SR 4.2", "Something else")
    with pytest.raises(SrCatalogStateError):
        correct_iec62443_sr_catalog(db_session)


def test_re_texts_follow_corrected_sr_4_3_title(db_session):
    crypto, _session_row = _legacy_fr4(db_session)
    db_session.add(
        RequirementEnhancement(
            id=uuid.uuid4(),
            security_requirement_id=crypto.id,
            enhancement_level=1,
            title="SR 4.2 — RE 1",
            description="old cryptography wording",
        )
    )
    db_session.flush()
    correct_iec62443_sr_catalog(db_session)
    init_requirement_enhancements(db_session)
    updated = (
        db_session.query(RequirementEnhancement)
        .filter(
            RequirementEnhancement.security_requirement_id == crypto.id,
            RequirementEnhancement.enhancement_level == 1,
        )
        .one()
    )
    assert updated.title == "SR 4.3 — RE 1"
    assert "cryptograph" in updated.description.lower()


def test_re_texts_stay_when_sr_1_10_title_still_says_biometrics(db_session, tenant):
    row = _add_sr(db_session, "SR 1.10", "Authentication using biometrics")
    _assess(db_session, tenant, row)
    enhancement = RequirementEnhancement(
        id=uuid.uuid4(),
        security_requirement_id=row.id,
        enhancement_level=1,
        title="SR 1.10 — RE 1",
        description="biometric authentication template",
    )
    db_session.add(enhancement)
    db_session.flush()
    correct_iec62443_sr_catalog(db_session)
    init_requirement_enhancements(db_session)
    db_session.refresh(enhancement)
    assert enhancement.description == "biometric authentication template"


def test_revert_restores_legacy_titles_when_nothing_is_assessed(db_session):
    crypto, _session_row = _legacy_fr4(db_session)
    biometric = _add_sr(db_session, "SR 1.10", "Authentication using biometrics", min_security_level=3)
    crypto_id = crypto.id
    correct_iec62443_sr_catalog(db_session)
    revert_iec62443_sr_catalog(db_session)

    restored = db_session.get(SecurityRequirement, crypto_id)
    assert restored.requirement_id == "SR 4.2"
    assert restored.title == "Use of cryptography"
    session_row = (
        db_session.query(SecurityRequirement)
        .filter(SecurityRequirement.requirement_id == "SR 4.3")
        .one()
    )
    assert session_row.title == "User session confidentiality"
    persistence = (
        db_session.query(SecurityRequirement)
        .filter(SecurityRequirement.title == "Information persistence")
        .one_or_none()
    )
    assert persistence is None
    db_session.refresh(biometric)
    assert biometric.title == "Authentication using biometrics"
    assert biometric.min_security_level == 3
