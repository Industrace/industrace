"""HttpOnly cookie helpers for MFA pending/setup handoff."""
from __future__ import annotations

from typing import Optional

from fastapi import Response

from app.config import settings

MFA_PENDING_COOKIE = "mfa_pending_cookie"
MFA_SETUP_COOKIE = "mfa_setup_cookie"


def _cookie_kwargs() -> dict:
    return {
        "httponly": True,
        "secure": settings.SECURE_COOKIES,
        "samesite": settings.SAME_SITE_COOKIES,
        "max_age": settings.MFA_PENDING_TOKEN_EXPIRE_MINUTES * 60,
        "path": "/",
    }


def set_mfa_pending_cookie(response: Response, token: str) -> None:
    response.set_cookie(key=MFA_PENDING_COOKIE, value=token, **_cookie_kwargs())


def set_mfa_setup_cookie(response: Response, token: str) -> None:
    response.set_cookie(key=MFA_SETUP_COOKIE, value=token, **_cookie_kwargs())


def clear_mfa_cookies(response: Response) -> None:
    for key in (MFA_PENDING_COOKIE, MFA_SETUP_COOKIE):
        response.delete_cookie(
            key=key,
            path="/",
            domain=None,
            secure=settings.SECURE_COOKIES,
            samesite=settings.SAME_SITE_COOKIES,
            httponly=True,
        )


def first_token(*candidates: Optional[str]) -> Optional[str]:
    for value in candidates:
        if value and str(value).strip():
            return str(value).strip()
    return None
