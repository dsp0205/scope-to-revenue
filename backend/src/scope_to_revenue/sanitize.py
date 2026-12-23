"""Text sanitization for values entering PostgreSQL.

PostgreSQL text and jsonb columns reject NUL (0x00) bytes, and other C0 control
characters have no business being stored from inbound email or model output.
Strip them at the boundary while preserving tabs, newlines, and carriage returns.
"""

from __future__ import annotations

import re
from typing import Any

_UNSAFE_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(value: str) -> str:
    """Remove NUL and non-whitespace control characters from text."""
    return _UNSAFE_CONTROL_RE.sub("", value)


def sanitize_json(value: Any) -> Any:
    """Recursively sanitize strings inside JSON-like structures."""
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, dict):
        return {
            (sanitize_text(key) if isinstance(key, str) else key): sanitize_json(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize_json(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_json(item) for item in value)
    return value
