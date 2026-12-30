"""Safe XML parsing helpers for untrusted vulnerability feeds."""
from __future__ import annotations

from pathlib import Path
from typing import Union

from defusedxml import ElementTree as SafeET

MAX_XML_FEED_BYTES = 5 * 1024 * 1024


class UnsafeXMLError(ValueError):
    """Raised when XML input is too large or cannot be parsed safely."""


def _ensure_size(content: bytes) -> bytes:
    if content is None:
        raise UnsafeXMLError("XML feed is empty")
    if len(content) > MAX_XML_FEED_BYTES:
        raise UnsafeXMLError("XML feed exceeds size limit")
    return content


def parse_xml_bytes(content: Union[bytes, str]):
    if isinstance(content, str):
        raw = content.encode("utf-8")
    else:
        raw = content or b""
    return SafeET.fromstring(_ensure_size(raw))


def parse_xml_file(file_path: Union[str, Path]):
    path = Path(file_path)
    size = path.stat().st_size
    if size > MAX_XML_FEED_BYTES:
        raise UnsafeXMLError("XML feed exceeds size limit")
    return SafeET.parse(str(path)).getroot()
