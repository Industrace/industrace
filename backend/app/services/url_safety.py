"""URL safety helpers to reduce SSRF risk on server-side fetches."""
from __future__ import annotations

import ipaddress
import socket
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse

import requests

_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
    }
)

ICS_ADVISORY_ALLOWED_HOST = "raw.githubusercontent.com"
ICS_ADVISORY_ALLOWED_PREFIX = "/icsadvprj/ICS-Advisory-Project/"

SSO_AZURE_HOSTS = frozenset(
    {
        "login.microsoftonline.com",
        "login.microsoft.com",
        "login.windows.net",
        "graph.microsoft.com",
        "sts.windows.net",
    }
)
SSO_GOOGLE_HOSTS = frozenset(
    {
        "accounts.google.com",
        "oauth2.googleapis.com",
        "www.googleapis.com",
        "openidconnect.googleapis.com",
    }
)


class UnsafeURLError(ValueError):
    """Raised when a URL is not safe for server-side fetching."""


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
        return True
    if ip.is_multicast or ip.is_unspecified:
        return True
    return any(ip in network for network in _BLOCKED_NETWORKS)


def _resolve_host_ips(hostname: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Unable to resolve host: {hostname}") from exc

    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for info in infos:
        addr = info[4][0]
        try:
            ips.append(ipaddress.ip_address(addr))
        except ValueError:
            continue
    if not ips:
        raise UnsafeURLError(f"Unable to resolve host: {hostname}")
    return ips


def validate_public_http_url(url: str, *, allow_http: bool = True) -> str:
    """
    Validate that *url* is an absolute http(s) URL targeting a public host.

    Returns the stripped URL on success; raises UnsafeURLError otherwise.
    """
    candidate = (url or "").strip()
    if not candidate:
        raise UnsafeURLError("URL is required")

    parsed = urlparse(candidate)
    scheme = (parsed.scheme or "").lower()
    allowed_schemes = {"http", "https"} if allow_http else {"https"}
    if scheme not in allowed_schemes:
        raise UnsafeURLError("Only http and https URLs are allowed")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise UnsafeURLError("URL host is required")
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".localhost"):
        raise UnsafeURLError("URL host is not allowed")

    # Literal IP in the URL
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None
    if literal_ip is not None and _is_blocked_ip(literal_ip):
        raise UnsafeURLError("URL targets a private or reserved address")

    for ip in _resolve_host_ips(hostname):
        if _is_blocked_ip(ip):
            raise UnsafeURLError("URL resolves to a private or reserved address")

    return candidate


def validate_ics_advisory_feed_url(url: str) -> str:
    """
    Restrict ICS Advisory fetches to the official GitHub raw CSV path.
    """
    candidate = validate_public_http_url(url, allow_http=False)
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""

    if host != ICS_ADVISORY_ALLOWED_HOST:
        raise UnsafeURLError(
            "ICS Advisory feed URL must use raw.githubusercontent.com"
        )
    if not path.startswith(ICS_ADVISORY_ALLOWED_PREFIX):
        raise UnsafeURLError(
            "ICS Advisory feed URL must point to icsadvprj/ICS-Advisory-Project"
        )
    if not path.lower().endswith(".csv"):
        raise UnsafeURLError("ICS Advisory feed URL must be a CSV file")

    return candidate


def validate_sso_url(url: str, *, provider: Optional[str] = None) -> str:
    """
    Restrict SSO/OIDC server-side fetches to HTTPS public hosts.

    Azure AD and Google are further limited to the official IdP hosts.
    """
    candidate = validate_public_http_url(url, allow_http=False)
    host = (urlparse(candidate).hostname or "").lower()
    if provider == "azure_ad" and host not in SSO_AZURE_HOSTS:
        raise UnsafeURLError("SSO URL host is not allowed for Azure AD")
    if provider == "google" and host not in SSO_GOOGLE_HOSTS:
        raise UnsafeURLError("SSO URL host is not allowed for Google")
    return candidate


def validate_sso_config_urls(provider: Optional[str], urls: dict) -> None:
    """Validate configurable SSO endpoints before they are stored or fetched."""
    for field, value in (urls or {}).items():
        if not value:
            continue
        if field == "tenant_domain":
            domain = str(value).strip()
            if not domain or any(ch in domain for ch in "/:@?#\\"):
                raise UnsafeURLError("SSO tenant_domain is invalid")
            if provider == "okta":
                validate_sso_url(f"https://{domain}/", provider=provider)
            continue
        if field == "redirect_uri":
            continue
        validate_sso_url(str(value), provider=provider)


_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 3


def _host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def _headers_for_host(headers: Optional[dict], original_host: str, current_host: str) -> dict:
    forwarded = dict(headers or {})
    if current_host != original_host:
        for name in list(forwarded):
            if name.lower() == "x-api-key":
                forwarded.pop(name)
    return forwarded


def safe_get(
    url: str,
    *,
    headers: Optional[dict] = None,
    timeout: int = 30,
    allow_http: bool = True,
    max_redirects: int = _MAX_REDIRECTS,
    validate: Optional[Callable[[str], str]] = None,
) -> requests.Response:
    """
    GET a public http(s) URL without following redirects blindly.

    Each hop is validated again. X-Api-Key is dropped when the host changes.
    """
    validator = validate or (
        lambda candidate: validate_public_http_url(candidate, allow_http=allow_http)
    )
    current = validator(url)
    original_host = _host_of(current)

    for _hop in range(max_redirects + 1):
        response = requests.get(
            current,
            headers=_headers_for_host(headers, original_host, _host_of(current)),
            timeout=timeout,
            allow_redirects=False,
        )
        if response.status_code not in _REDIRECT_STATUSES:
            return response
        location = response.headers.get("Location")
        if not location:
            return response
        current = validator(urljoin(current, location))
    raise UnsafeURLError("Too many redirects")


def safe_post(
    url: str,
    *,
    data: Optional[dict] = None,
    json: Optional[dict] = None,
    headers: Optional[dict] = None,
    timeout: int = 30,
    allow_http: bool = False,
    max_redirects: int = _MAX_REDIRECTS,
    validate: Optional[Callable[[str], str]] = None,
) -> requests.Response:
    """
    POST a public http(s) URL without following redirects blindly.

    Each hop is validated again.
    """
    validator = validate or (
        lambda candidate: validate_public_http_url(candidate, allow_http=allow_http)
    )
    current = validator(url)
    original_host = _host_of(current)

    for _hop in range(max_redirects + 1):
        response = requests.post(
            current,
            data=data,
            json=json,
            headers=_headers_for_host(headers, original_host, _host_of(current)),
            timeout=timeout,
            allow_redirects=False,
        )
        if response.status_code not in _REDIRECT_STATUSES:
            return response
        location = response.headers.get("Location")
        if not location:
            return response
        current = validator(urljoin(current, location))
        data = None
        json = None
    raise UnsafeURLError("Too many redirects")
