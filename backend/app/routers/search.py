from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.services.rbac import check_permission, require_section_access
from app.services.inventory_search import run_global_search

router = APIRouter(
    prefix="/search",
    tags=["search"],
    dependencies=[Depends(require_section_access("utility"))],
)

_SEARCH_SECTIONS = {
    "asset": "assets",
    "contact": "contacts",
    "supplier": "suppliers",
    "manufacturer": "manufacturers",
    "site": "sites",
    "location": "locations",
    "area": "areas",
    "zone": "security_zones",
    "cve": "vulnerabilities",
}


@router.get("/global")
def global_search(
    q: str = Query(..., min_length=1, description="Search query"),
    limit: int = Query(
        5, ge=1, le=20, description="Maximum number of results per category"
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Global search across entities the current user is allowed to read.
    """
    visible = {
        kind
        for kind, section in _SEARCH_SECTIONS.items()
        if check_permission(current_user, section, 1)
    }
    return run_global_search(
        db,
        current_user.tenant_id,
        q,
        limit,
        visible_types=visible,
        include_sensitive_details=True,
    )
