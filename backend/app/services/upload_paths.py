from pathlib import Path
from typing import Iterable
import uuid


def build_safe_filename(original_filename: str, allowed_suffixes: Iterable[str]) -> str:
    """
    Build a server-side filename using a UUID and a validated suffix.
    """
    suffix = Path(original_filename or "").suffix.lower()
    normalized = {ext.lower() for ext in allowed_suffixes}
    if suffix not in normalized:
        raise ValueError("invalid_file_suffix")
    return f"{uuid.uuid4()}{suffix}"


def tenant_scoped_upload_path(
    upload_root: Path, tenant_id, folder_name: str, filename: str
) -> tuple[Path, Path]:
    """
    Return (relative_path, absolute_path) and ensure the absolute path resolves
    within the tenant-scoped upload folder.
    """
    tenant_root = (upload_root / "tenants" / str(tenant_id) / folder_name).resolve()
    absolute_path = (tenant_root / filename).resolve()

    if tenant_root not in absolute_path.parents:
        raise ValueError("unsafe_upload_path")

    relative_path = absolute_path.relative_to(upload_root.resolve())
    return relative_path, absolute_path


def resolve_stored_upload_path(upload_root: Path, stored_relative_path: str) -> Path:
    """
    Resolve a previously persisted relative path and ensure it remains under the
    configured upload root.
    """
    root = upload_root.resolve()
    resolved = (root / stored_relative_path).resolve()
    if root not in resolved.parents:
        raise ValueError("unsafe_stored_path")
    return resolved
