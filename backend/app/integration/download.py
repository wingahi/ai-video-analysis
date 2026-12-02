from __future__ import annotations

import ipaddress
import socket
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

from app.api.errors import AppError

MAX_REDIRECTS = 3
CHUNK_SIZE = 1024 * 1024


def _assert_public_host(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise AppError("INVALID_REQUEST", "only http/https URLs are allowed")
    if not parsed.hostname:
        raise AppError("INVALID_REQUEST", "URL host is required")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise AppError("INVALID_REQUEST", "URL host cannot be resolved") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        ):
            raise AppError("INVALID_REQUEST", "private or reserved address is not allowed")


def download_to_file(
    url: str,
    dest: Path,
    *,
    max_bytes: int,
    timeout_seconds: int = 600,
) -> int:
    """Download a URL to dest with SSRF checks, redirect limits and size cap."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    current = url
    with httpx.Client(follow_redirects=False, timeout=timeout_seconds) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _assert_public_host(current)
            with client.stream("GET", current) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise AppError("INVALID_REQUEST", "redirect without location")
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise AppError(
                        "INVALID_REQUEST",
                        f"download failed with status {response.status_code}",
                    )
                declared = response.headers.get("content-length")
                if declared and int(declared) > max_bytes:
                    raise AppError("PAYLOAD_TOO_LARGE", "remote file exceeds size limit")
                with dest.open("wb") as handle:
                    for chunk in response.iter_bytes(CHUNK_SIZE):
                        total += len(chunk)
                        if total > max_bytes:
                            raise AppError("PAYLOAD_TOO_LARGE", "remote file exceeds size limit")
                        handle.write(chunk)
                return total
    raise AppError("INVALID_REQUEST", "too many redirects")
