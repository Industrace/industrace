# backend/app/routers/evidence.py
"""
API endpoints for managing Evidence
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from typing import List, Optional
from uuid import UUID

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.services.feature_guard import require_iec62443_enabled
from app.services.rbac import require_section_access
from app.services.tenant_fk import validate_evidence_foreign_keys
from app.schemas.evidence import EvidenceCreate, EvidenceUpdate, EvidenceResponse
from app.crud import evidence as crud_evidence
from app.errors.exceptions import ErrorCodeException
from app.errors.error_codes import ErrorCode
import logging

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/evidence",
    tags=["evidence"],
    dependencies=[
        Depends(require_iec62443_enabled),
        Depends(require_section_access("evidence")),
    ],
)


def _related_name(related, tenant_id, attr="name"):
    """Serialize a relationship name only when it belongs to the caller tenant.

    Global catalog rows (no tenant_id) are allowed.
    """
    if related is None:
        return None
    related_tenant = getattr(related, "tenant_id", None)
    if related_tenant is not None and related_tenant != tenant_id:
        return None
    return getattr(related, attr, None)


def _evidence_response(evidence, tenant_id, creator_name=None) -> EvidenceResponse:
    if creator_name is None:
        creator = evidence.creator
        if creator is not None and getattr(creator, "tenant_id", None) == tenant_id:
            creator_name = getattr(creator, "full_name", None) or getattr(creator, "name", None)
    return EvidenceResponse(
        **evidence.__dict__,
        creator_name=creator_name,
        asset_name=_related_name(evidence.asset, tenant_id),
        zone_name=_related_name(evidence.zone, tenant_id),
        capability_name=_related_name(evidence.capability, tenant_id),
    )


@router.get("", response_model=List[EvidenceResponse])
def list_evidences(
    asset_id: Optional[UUID] = None,
    zone_id: Optional[UUID] = None,
    conduit_id: Optional[UUID] = None,
    capability_id: Optional[UUID] = None,
    sr_assessment_id: Optional[UUID] = None,
    source: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lista Evidence con filtri opzionali"""
    evidences = crud_evidence.get_evidences_by_filter(
        db,
        tenant_id=current_user.tenant_id,
        asset_id=asset_id,
        zone_id=zone_id,
        conduit_id=conduit_id,
        capability_id=capability_id,
        sr_assessment_id=sr_assessment_id,
        source=source
    )

    return [
        _evidence_response(ev, current_user.tenant_id)
        for ev in evidences
    ]


@router.post("", response_model=EvidenceResponse, status_code=201)
def create_evidence(
    evidence_data: EvidenceCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Crea una nuova Evidence"""
    payload = evidence_data.model_dump(exclude_unset=True)
    validate_evidence_foreign_keys(db, current_user.tenant_id, payload)
    evidence = crud_evidence.create_evidence(
        db,
        payload,
        tenant_id=current_user.tenant_id,
        created_by=current_user.id
    )

    return _evidence_response(
        evidence, current_user.tenant_id, creator_name=current_user.name
    )


@router.get("/{evidence_id}", response_model=EvidenceResponse)
def get_evidence(
    evidence_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Recupera una Evidence per ID"""
    evidence = crud_evidence.get_evidence(db, evidence_id, current_user.tenant_id)
    if not evidence:
        raise ErrorCodeException(status_code=404, error_code=ErrorCode.EVIDENCE_NOT_FOUND)

    return _evidence_response(evidence, current_user.tenant_id)


@router.put("/{evidence_id}", response_model=EvidenceResponse)
def update_evidence(
    evidence_id: UUID,
    evidence_data: EvidenceUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Aggiorna una Evidence"""
    payload = evidence_data.model_dump(exclude_unset=True)
    validate_evidence_foreign_keys(db, current_user.tenant_id, payload)
    evidence = crud_evidence.update_evidence(
        db,
        evidence_id,
        current_user.tenant_id,
        payload,
    )
    if not evidence:
        raise ErrorCodeException(status_code=404, error_code=ErrorCode.EVIDENCE_NOT_FOUND)

    return _evidence_response(evidence, current_user.tenant_id)


@router.delete("/{evidence_id}", status_code=204)
def delete_evidence(
    evidence_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Elimina una Evidence"""
    if not crud_evidence.delete_evidence(db, evidence_id, current_user.tenant_id):
        raise ErrorCodeException(status_code=404, error_code=ErrorCode.EVIDENCE_NOT_FOUND)
