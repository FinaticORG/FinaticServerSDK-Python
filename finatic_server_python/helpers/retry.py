"""Retry policy for idempotent SDK requests (used by :mod:`.transport`)."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Mapping
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import aiohttp

RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
KEYED_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
DEFAULT_MAX_RETRIES = 3
BASE_DELAY_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 8.0
MAX_RETRY_AFTER_SECONDS = 60.0
RETRYABLE_EXCEPTIONS: tuple[type[BaseException], ...] = (
    aiohttp.ClientConnectionError,
    asyncio.TimeoutError,
    ConnectionError,
)


def _header(headers: Mapping[str, Any] | None, name: str) -> str | None:
    if not headers:
        return None
    wanted = name.lower()
    for key, value in headers.items():
        if str(key).lower() == wanted and value:
            return str(value)
    return None


def is_retryable_request(method: str, headers: Mapping[str, Any] | None) -> bool:
    """GET/HEAD/OPTIONS always; writes only when they carry an Idempotency-Key."""
    verb = method.upper()
    if verb in IDEMPOTENT_METHODS:
        return True
    if verb in KEYED_METHODS:
        key = _header(headers, "Idempotency-Key")
        return bool(key and key.strip())
    return False


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Return seconds to wait from a Retry-After header (delta or HTTP-date)."""
    if not value:
        return None
    text = value.strip()
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    return max(0.0, (when - current).total_seconds())


def backoff_delay(attempt: int) -> float:
    """Full-jitter exponential backoff for retry ``attempt`` (0-based)."""
    return random.uniform(0, min(MAX_BACKOFF_SECONDS, BASE_DELAY_SECONDS * 2**attempt))


__all__ = [
    "DEFAULT_MAX_RETRIES",
    "MAX_RETRY_AFTER_SECONDS",
    "RETRYABLE_EXCEPTIONS",
    "RETRYABLE_STATUSES",
    "backoff_delay",
    "is_retryable_request",
    "parse_retry_after",
]
