from pathlib import Path

import pytest

from app.services.upload_paths import (
    build_safe_filename,
    resolve_stored_upload_path,
    tenant_scoped_upload_path,
)


def test_build_safe_filename_keeps_only_suffix():
    safe_name = build_safe_filename("../../evil.png", {".png", ".jpg"})
    assert safe_name.endswith(".png")
    assert "/" not in safe_name
    assert "\\" not in safe_name


def test_build_safe_filename_rejects_disallowed_suffix():
    with pytest.raises(ValueError):
        build_safe_filename("payload.exe", {".png", ".jpg"})


def test_tenant_scoped_upload_path_rejects_traversal():
    with pytest.raises(ValueError):
        tenant_scoped_upload_path(
            Path("uploads"),
            "tenant-a",
            "photos",
            "../../../../tmp/evil.png",
        )


def test_tenant_scoped_upload_path_allows_regular_filename():
    relative, absolute = tenant_scoped_upload_path(
        Path("uploads"),
        "tenant-a",
        "photos",
        "abc.png",
    )
    assert str(relative).endswith("tenants/tenant-a/photos/abc.png")
    assert absolute.name == "abc.png"


def test_resolve_stored_upload_path_rejects_escape():
    with pytest.raises(ValueError):
        resolve_stored_upload_path(Path("uploads"), "../../etc/passwd")


def test_resolve_stored_upload_path_accepts_tenant_path():
    path = resolve_stored_upload_path(
        Path("uploads"), "tenants/tenant-a/documents/file.pdf"
    )
    assert path.name == "file.pdf"
