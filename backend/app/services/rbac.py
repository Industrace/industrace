from fastapi import Depends, HTTPException, status, Request
from app.services.auth import get_current_user
from app.models import User
from typing import Optional

_BULK_PATH_KEYWORDS = ("bulk", "/import/", "recalculate-all", "recalculate", "/empty")


def _resolve_min_level(method: str, path: str) -> int:
    """Infer minimum RBAC level from HTTP method and route path."""
    path_lower = path.lower()
    if any(keyword in path_lower for keyword in _BULK_PATH_KEYWORDS):
        return 4
    method_upper = method.upper()
    if method_upper in ("GET", "HEAD", "OPTIONS"):
        return 1
    if method_upper == "DELETE":
        return 3
    if method_upper in ("POST", "PUT", "PATCH"):
        return 2
    return 1


def _enforce_permission(current_user: User, section: str, min_level: int) -> None:
    role = getattr(current_user, "role", None)
    if not role or not role.permissions:
        user_level = 0
    else:
        effective_permissions = (
            role.get_effective_permissions()
            if hasattr(role, "get_effective_permissions")
            else role.permissions
        )
        user_level = effective_permissions.get(section, 0)

    if user_level < min_level:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Permission denied for {section} (required: {min_level}, user: {user_level})",
        )


def require_section_access(
    section: str,
    skip_path_contains: tuple = (),
):
    """
    Router-level RBAC: infer permission level from HTTP method and path.
    Use skip_path_contains for self-service routes (e.g. /users/me).
    """

    def dependency(
        request: Request,
        current_user: User = Depends(get_current_user),
    ):
        path = request.url.path
        for fragment in skip_path_contains:
            if fragment in path:
                return True
        min_level = _resolve_min_level(request.method, path)
        _enforce_permission(current_user, section, min_level)
        return True

    return dependency


def require_permission(section: str, min_level: int):
    """
    Dependency FastAPI per RBAC basato su ruolo.
    section: nome della sezione (es: 'assets', 'vulnerabilities', ...)
    min_level: livello minimo richiesto (0=none, 1=read, 2=write, 3=delete, 4=bulk)
    """
    def dependency(current_user: User = Depends(get_current_user)):
        _enforce_permission(current_user, section, min_level)
        return True
    return dependency


def check_permission(user: User, section: str, min_level: int = 1) -> bool:
    """
    Utility function per verificare permessi programmaticamente.
    
    Args:
        user: L'utente di cui verificare i permessi
        section: La sezione di permesso da verificare
        min_level: Il livello minimo richiesto (default: 1 = read)
    
    Returns:
        True se l'utente ha il permesso richiesto, False altrimenti
    """
    role = getattr(user, "role", None)
    if not role or not role.permissions:
        return False
    
    effective_permissions = role.get_effective_permissions() if hasattr(role, 'get_effective_permissions') else role.permissions
    user_level = effective_permissions.get(section, 0)
    return user_level >= min_level


def get_effective_permission_map(role) -> dict:
    """Return the effective permission map for a role, including inheritance."""
    if not role:
        return {}
    if hasattr(role, "get_effective_permissions"):
        return role.get_effective_permissions() or {}
    return role.permissions or {}


def _permission_level(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def permission_map_exceeds(candidate_perms: dict, ceiling_perms: dict) -> bool:
    """True if candidate_perms grants any section level higher than ceiling_perms."""
    for section, level in (candidate_perms or {}).items():
        if _permission_level(level) > _permission_level((ceiling_perms or {}).get(section, 0)):
            return True
    return False


def role_exceeds_caller_permissions(caller: User, target_role) -> bool:
    """True if target_role grants any section level higher than the caller."""
    caller_perms = get_effective_permission_map(getattr(caller, "role", None))
    target_perms = get_effective_permission_map(target_role)
    return permission_map_exceeds(target_perms, caller_perms)


def merge_role_permissions(permissions, parent_role, is_inheritable: bool = True) -> dict:
    """Compute effective permissions for a role definition, including parent inheritance."""
    effective = dict(permissions or {})
    if parent_role and is_inheritable:
        for section, level in get_effective_permission_map(parent_role).items():
            parent_level = _permission_level(level)
            current_level = _permission_level(effective.get(section, 0))
            if parent_level > current_level:
                effective[section] = parent_level
    return effective


def assert_permission_map_allowed(caller: User, permissions: dict) -> None:
    """Reject unknown sections, invalid levels, or grants above the caller's ceiling."""
    from app.errors.exceptions import ErrorCodeException
    from app.errors.error_codes import ErrorCode
    from app.services.rbac_permissions import ALL_SECTIONS

    if permissions is None:
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.INVALID_INPUT,
            detail="permissions are required",
        )

    allowed_sections = set(ALL_SECTIONS)
    normalized = {}
    for section, level in permissions.items():
        if section not in allowed_sections:
            raise ErrorCodeException(
                status_code=400,
                error_code=ErrorCode.INVALID_INPUT,
                detail=f"Unknown permission section: {section}",
            )
        try:
            numeric_level = int(level)
        except (TypeError, ValueError):
            raise ErrorCodeException(
                status_code=400,
                error_code=ErrorCode.INVALID_INPUT,
                detail=f"Invalid permission level for {section}",
            )
        if numeric_level < 0 or numeric_level > 4:
            raise ErrorCodeException(
                status_code=400,
                error_code=ErrorCode.INVALID_INPUT,
                detail=f"Permission level for {section} must be between 0 and 4",
            )
        normalized[section] = numeric_level

    caller_perms = get_effective_permission_map(getattr(caller, "role", None))
    if permission_map_exceeds(normalized, caller_perms):
        raise ErrorCodeException(
            status_code=403,
            error_code=ErrorCode.ACCESS_DENIED,
            detail="Cannot grant permissions higher than the caller",
        )


def assert_role_definition_allowed(
    db,
    caller: User,
    permissions: dict,
    parent_role_id=None,
    is_inheritable: bool = True,
    target_role=None,
) -> None:
    """Reject role writes that escalate privileges or attach a foreign parent.

    Direct permissions and inherited parent permissions must stay at or below
    the caller's effective permissions. parent_role_id must belong to the
    caller tenant. Non-admin callers (roles < 3) cannot raise their own role.
    """
    from app.errors.exceptions import ErrorCodeException
    from app.errors.error_codes import ErrorCode
    from app.models import Role

    parent_role = None
    if parent_role_id is not None:
        parent_role = (
            db.query(Role)
            .filter(
                Role.id == parent_role_id,
                Role.tenant_id == caller.tenant_id,
                Role.is_active == True,
            )
            .first()
        )
        if not parent_role:
            raise ErrorCodeException(
                status_code=404,
                error_code=ErrorCode.ROLE_NOT_FOUND,
                detail="Parent role not found",
            )

    effective = merge_role_permissions(permissions, parent_role, is_inheritable)
    assert_permission_map_allowed(caller, effective)

    if target_role is not None and caller.role_id == target_role.id:
        if get_user_permission_level(caller, "roles") < 3:
            current_effective = get_effective_permission_map(getattr(caller, "role", None))
            if permission_map_exceeds(effective, current_effective):
                raise ErrorCodeException(
                    status_code=403,
                    error_code=ErrorCode.ACCESS_DENIED,
                    detail="Cannot raise your own role",
                )


def assert_role_assignment_allowed(
    db,
    caller: User,
    role_id,
    target_user: Optional[User] = None,
) -> None:
    """Reject cross-tenant roles, privilege escalation, and self-role changes.

    Caller must already have users write permission from the router. The target
    role must belong to the caller tenant and must not grant a higher level on
    any section than the caller holds. Non-admin callers cannot change their
    own role_id. Tenant admins (users >= 3) may assign tenant roles at or below
    their own effective permissions.
    """
    from app.errors.exceptions import ErrorCodeException
    from app.errors.error_codes import ErrorCode
    from app.models import Role

    if role_id is None:
        raise ErrorCodeException(
            status_code=400,
            error_code=ErrorCode.INVALID_INPUT,
            detail="role_id is required",
        )

    role = (
        db.query(Role)
        .filter(
            Role.id == role_id,
            Role.tenant_id == caller.tenant_id,
            Role.is_active == True,
        )
        .first()
    )
    if not role:
        raise ErrorCodeException(
            status_code=404,
            error_code=ErrorCode.ROLE_NOT_FOUND,
            detail="Role not found",
        )

    if role_exceeds_caller_permissions(caller, role):
        raise ErrorCodeException(
            status_code=403,
            error_code=ErrorCode.ACCESS_DENIED,
            detail="Cannot assign a role with higher privileges than the caller",
        )

    if target_user is not None:
        if target_user.tenant_id != caller.tenant_id:
            raise ErrorCodeException(
                status_code=404,
                error_code=ErrorCode.USER_NOT_FOUND,
                detail="User not found",
            )
        target_role = getattr(target_user, "role", None)
        if target_role is None and target_user.role_id:
            target_role = (
                db.query(Role)
                .filter(Role.id == target_user.role_id, Role.tenant_id == caller.tenant_id)
                .first()
            )
        if target_role is not None and role_exceeds_caller_permissions(caller, target_role):
            raise ErrorCodeException(
                status_code=403,
                error_code=ErrorCode.ACCESS_DENIED,
                detail="Cannot change a user whose current role is above the caller",
            )

    if target_user is not None and target_user.id == caller.id:
        if target_user.role_id != role_id and get_user_permission_level(caller, "users") < 3:
            raise ErrorCodeException(
                status_code=403,
                error_code=ErrorCode.ACCESS_DENIED,
                detail="Cannot change your own role",
            )


def get_user_permission_level(user: User, section: str) -> int:
    """
    Ottiene il livello di permesso dell'utente per una sezione specifica.
    
    Args:
        user: L'utente di cui ottenere i permessi
        section: La sezione di permesso
    
    Returns:
        Il livello di permesso (0-4) o 0 se non ha permessi
    """
    role = getattr(user, "role", None)
    if not role or not role.permissions:
        return 0
    
    effective_permissions = role.get_effective_permissions() if hasattr(role, 'get_effective_permissions') else role.permissions
    return effective_permissions.get(section, 0)
