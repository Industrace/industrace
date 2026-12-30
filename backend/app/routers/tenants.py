# routers/tenants.py

from typing import List
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app import schemas
from app.database import get_db
from app.services.audit_decorator import audit_log_action
from app.models import Tenant, User
from app.crud import tenants as crud_tenants
from app.services.auth import get_current_user
from app.services.rbac import require_section_access
from app.errors.exceptions import ErrorCodeException
from app.errors.error_codes import ErrorCode

router = APIRouter(
    prefix="/tenants",
    tags=["tenants"],
    dependencies=[Depends(require_section_access("roles"))],
)


@router.post("", response_model=schemas.Tenant)
@audit_log_action("create", "Tenant", model_class=Tenant)
def create_tenant(
    tenant: schemas.Tenant,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    raise ErrorCodeException(
        status_code=403,
        error_code=ErrorCode.ACCESS_DENIED,
        detail="Tenant creation is not available to tenant users",
    )


@router.get("", response_model=List[schemas.Tenant])
@audit_log_action("list", "Tenant", model_class=Tenant)
def list_tenants(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return crud_tenants.get_tenants(
        db, skip=skip, limit=limit, tenant_id=current_user.tenant_id
    )
