"""Svix-compatible webhook signature verification (pure stdlib).

AgentMail and Resend both deliver webhooks through Svix with headers
``svix-id``, ``svix-timestamp`` and ``svix-signature``. Signed content is
``{id}.{timestamp}.{raw_body}``; the key is the base64 part of the ``whsec_``
secret; signatures are base64 HMAC-SHA256 values in ``v1,<sig>`` tokens.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
from collections.abc import Mapping

DEFAULT_TOLERANCE_SECONDS = 300


def _header(headers: Mapping[str, str], name: str) -> str:
    for key, value in headers.items():
        if key.lower() == name:
            return value
    return ""


def _decode_secret(secret: str) -> bytes:
    token = secret.strip()
    if token.startswith("whsec_"):
        token = token[len("whsec_") :]
    try:
        return base64.b64decode(token, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("webhook secret must be base64 (with optional whsec_ prefix)") from exc


def compute_signature(*, svix_id: str, timestamp: str, raw_body: bytes, secret: str) -> str:
    key = _decode_secret(secret)
    signed = f"{svix_id}.{timestamp}.".encode() + raw_body
    digest = hmac.new(key, signed, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_svix_signature(
    *,
    raw_body: bytes,
    headers: Mapping[str, str],
    secret: str,
    now: float | None = None,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
) -> bool:
    """Return True only when the Svix signature is valid and fresh."""
    svix_id = _header(headers, "svix-id").strip()
    svix_timestamp = _header(headers, "svix-timestamp").strip()
    svix_signature = _header(headers, "svix-signature").strip()
    if not (svix_id and svix_timestamp and svix_signature and secret):
        return False
    try:
        timestamp_int = int(svix_timestamp)
    except ValueError:
        return False
    current = time.time() if now is None else now
    if abs(current - timestamp_int) > tolerance_seconds:
        return False
    try:
        expected = compute_signature(
            svix_id=svix_id, timestamp=svix_timestamp, raw_body=raw_body, secret=secret
        )
    except ValueError:
        return False
    for token in svix_signature.split(" "):
        if "," not in token:
            continue
        version, provided = token.split(",", 1)
        if version == "v1" and hmac.compare_digest(provided, expected):
            return True
    return False
