"""Destination checks for tenant-configured SMTP and syslog collectors.

On-prem deployments commonly send mail and audit logs to internal RFC1918
relays, so private addresses are allowed. Loopback, link-local, metadata,
multicast, unspecified, and reserved destinations are blocked to reduce
SSRF and local port-scan risk. Clients receive generic errors; raw
connection failures stay in server logs.
"""
from __future__ import annotations

import ipaddress
import socket
from typing import Optional

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
    }
)

_METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)


class UnsafeOutboundHostError(ValueError):
    """Raised when a configured SMTP/syslog host is not allowed."""


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip in _METADATA_IPS:
        return True
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return True
    if ip.is_reserved:
        return True
    return False


def _resolve_host_ips(hostname: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise UnsafeOutboundHostError("Destination host is not allowed") from exc

    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for info in infos:
        addr = info[4][0]
        try:
            ips.append(ipaddress.ip_address(addr))
        except ValueError:
            continue
    if not ips:
        raise UnsafeOutboundHostError("Destination host is not allowed")
    return ips


def validate_outbound_service_host(host: Optional[str]) -> str:
    """Return a stripped host if it is safe for SMTP/syslog connections."""
    candidate = (host or "").strip().rstrip(".")
    if not candidate:
        raise UnsafeOutboundHostError("Destination host is required")
    if any(ch in candidate for ch in "/\\:@?#[]"):
        raise UnsafeOutboundHostError("Destination host is not allowed")

    hostname = candidate.lower()
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".localhost"):
        raise UnsafeOutboundHostError("Destination host is not allowed")

    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        if _is_blocked_ip(literal_ip):
            raise UnsafeOutboundHostError("Destination host is not allowed")
        return candidate

    for ip in _resolve_host_ips(hostname):
        if _is_blocked_ip(ip):
            raise UnsafeOutboundHostError("Destination host is not allowed")
    return candidate


def validate_outbound_service_port(port: Optional[int], default: int) -> int:
    value = default if port is None else int(port)
    if value < 1 or value > 65535:
        raise UnsafeOutboundHostError("Destination port is not allowed")
    return value
