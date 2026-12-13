"""Verify Finatic webhook deliveries.

Finatic signs each delivery with HMAC-SHA256 over the exact raw request body,
keyed with the endpoint's signing secret (its UTF-8 bytes, used as-is), and
sends ``Finatic-Signature: sha256=<hex>`` (mirrored as ``X-Finatic-Signature``).
The ``Finatic-Timestamp`` header is not covered by the signature, so the replay
window is checked against the signed body's ``createdAt``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any, cast

from .finatic_fdx_typed_dicts import FDXWebhookPayloadDict

SIGNATURE_HEADERS = ("finatic-signature", "x-finatic-signature")
SIGNATURE_PREFIX = "sha256="
DEFAULT_TOLERANCE_SECONDS = 300
_HEX_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


class WebhookVerificationError(Exception):
    """A webhook delivery failed verification; ``reason`` is a stable code.

    Reasons: ``missing_signature``, ``invalid_signature_format``,
    ``signature_mismatch``, ``invalid_payload``, ``missing_timestamp``,
    ``timestamp_outside_tolerance``.
    """

    def __init__(self, reason: str, message: str | None = None) -> None:
        super().__init__(message or reason)
        self.reason = reason


def _header(headers: Mapping[str, Any], names: tuple[str, ...]) -> str | None:
    lowered: dict[str, Any] = {}
    for key, value in headers.items():
        lowered.setdefault(str(key).lower(), value)
    for name in names:
        value = lowered.get(name)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else None
        if isinstance(value, bytes):
            value = value.decode("latin-1")
        if value:
            return str(value).strip()
    return None


def _parse_instant(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _now(now: datetime | float | int | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return datetime.fromtimestamp(float(now), tz=timezone.utc)


def verify_webhook(
    payload: str | bytes | bytearray,
    headers: Mapping[str, Any],
    secret: str,
    tolerance_seconds: float | None = DEFAULT_TOLERANCE_SECONDS,
    *,
    now: datetime | float | int | None = None,
) -> FDXWebhookPayloadDict:
    """Verify a Finatic webhook delivery and return the parsed event.

    ``payload`` must be the raw request body (``str`` or ``bytes``) exactly as
    received; a parsed dict cannot be re-serialized to the signed bytes.
    ``tolerance_seconds`` bounds ``|now - createdAt|``; pass ``None`` or ``0``
    to skip the replay window (for example when processing a manual
    redelivery), and deduplicate on ``eventId`` either way.

    Raises ``WebhookVerificationError`` (with ``reason``) on any failure.

    @example
    ```python
    event = verify_webhook(request.body, request.headers, os.environ["FINATIC_WEBHOOK_SECRET"])
    print(event["eventType"], event["eventId"])
    ```
    """
    if isinstance(payload, str):
        body = payload.encode("utf-8")
    elif isinstance(payload, (bytes, bytearray)):
        body = bytes(payload)
    else:
        raise TypeError(
            "verify_webhook needs the raw request body (str or bytes); "
            "a parsed object cannot reproduce the signed bytes"
        )
    if not secret:
        raise ValueError("verify_webhook needs the endpoint signing secret")

    signature = _header(headers, SIGNATURE_HEADERS)
    if not signature:
        raise WebhookVerificationError(
            "missing_signature", "Finatic-Signature header is missing"
        )
    if not signature.startswith(SIGNATURE_PREFIX) or not _HEX_SHA256.match(
        signature[len(SIGNATURE_PREFIX) :]
    ):
        raise WebhookVerificationError(
            "invalid_signature_format", "Finatic-Signature must be sha256=<hex>"
        )
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature[len(SIGNATURE_PREFIX) :].lower()):
        raise WebhookVerificationError(
            "signature_mismatch", "webhook signature does not match"
        )

    try:
        event = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise WebhookVerificationError(
            "invalid_payload", "webhook body is not valid JSON"
        ) from error
    if not isinstance(event, dict):
        raise WebhookVerificationError(
            "invalid_payload", "webhook body must be a JSON object"
        )

    if tolerance_seconds:
        created_at = _parse_instant(event.get("createdAt") or event.get("occurred_at"))
        if created_at is None:
            raise WebhookVerificationError(
                "missing_timestamp", "webhook body has no valid createdAt"
            )
        skew = abs((_now(now) - created_at).total_seconds())
        if skew > float(tolerance_seconds):
            raise WebhookVerificationError(
                "timestamp_outside_tolerance",
                f"webhook createdAt is {skew:.0f}s from now "
                f"(tolerance {tolerance_seconds}s)",
            )
    return cast(FDXWebhookPayloadDict, event)


__all__ = [
    "DEFAULT_TOLERANCE_SECONDS",
    "WebhookVerificationError",
    "verify_webhook",
]
