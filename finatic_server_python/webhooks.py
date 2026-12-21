"""Verify Finatic webhook deliveries (signature v2 with v1 fallback).

v2 (current): ``Finatic-Signature-Timestamp`` is the Unix-seconds *send time* of
the attempt and ``Finatic-Signature-V2`` is ``v2=<hex>``, HMAC-SHA256 of
``<timestamp>.<raw body>`` keyed with the endpoint secret's UTF-8 bytes (used
as-is). The replay window is measured on that signed send time, never on the
event's ``createdAt``, so late deliveries (retries, backlog after an outage)
still verify.

v1 (compatibility): ``Finatic-Signature: sha256=<hex>`` over the raw body. v1
has no signed send time, so no freshness check applies to v1-only deliveries.

During a secret rotation overlap Finatic sends one signature per active secret
(comma-separated); pass every active secret to ``verify_webhook``.

Deliveries are at-least-once: retries reuse ``eventId``, so deduplicate on it.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any, get_args, get_type_hints

from pydantic import ValidationError, field_validator

import finatic_server_python.openapi.decimal_json as decimal_json
from finatic_server_python.openapi.models.fdx_webhook_payload import FDXWebhookPayload

from .finatic_fdx_typed_dicts import FDXWebhookPayloadDict

SIGNATURE_HEADERS = ("finatic-signature", "x-finatic-signature")
SIGNATURE_V2_HEADERS = ("finatic-signature-v2", "x-finatic-signature-v2")
SIGNATURE_TIMESTAMP_HEADERS = (
    "finatic-signature-timestamp",
    "x-finatic-signature-timestamp",
)
DEFAULT_TOLERANCE_SECONDS = 300
_V1_ENTRY = re.compile(r"^sha256=([0-9a-fA-F]{64})$")
_V2_ENTRY = re.compile(r"^v2=([0-9a-fA-F]{64})$")
_TIMESTAMP = re.compile(r"^[0-9]{1,12}$")

#: Event types in the OpenAPI contract this SDK was generated from.
KNOWN_WEBHOOK_EVENT_TYPES: frozenset[str] = frozenset(
    get_args(get_type_hints(FDXWebhookPayloadDict)["eventType"])
)


class WebhookEvent(FDXWebhookPayload):
    """A verified delivery: ``FDXWebhookPayload`` plus forward compatibility.

    ``eventType`` may be newer than this SDK (``is_known_event_type`` is then
    ``False``); every other field is validated against the generated model.
    Unknown JSON keys are kept in ``additional_properties``.
    """

    @field_validator("event_type")
    def event_type_validate_enum(cls, value: str) -> str:  # noqa: N805
        """Accept event types added after this SDK was generated."""
        return value

    @property
    def is_known_event_type(self) -> bool:
        """Whether ``event_type`` is in this SDK's generated contract."""
        return self.event_type in KNOWN_WEBHOOK_EVENT_TYPES


class WebhookVerificationError(Exception):
    """A webhook delivery failed verification; ``reason`` is a stable code.

    Reasons: ``missing_signature``, ``invalid_signature_format``,
    ``signature_mismatch``, ``invalid_payload``, ``timestamp_outside_tolerance``.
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


def _now(now: datetime | float | int | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return datetime.fromtimestamp(float(now), tz=timezone.utc)


def _validated_event(event: dict[str, Any]) -> WebhookEvent:
    try:
        model: WebhookEvent | None = WebhookEvent.from_dict(event)
    except (ValidationError, ValueError) as error:
        raise WebhookVerificationError(
            "invalid_payload",
            f"signature is valid but the body does not match FDXWebhookPayload: {error}",
        ) from error
    if model is None:  # pragma: no cover - only for a None body
        raise WebhookVerificationError("invalid_payload", "webhook body is empty")
    return model


def _parse_entries(header: str, pattern: re.Pattern[str]) -> list[bytes] | None:
    entries = [part.strip() for part in header.split(",") if part.strip()]
    if not entries:
        return None
    out: list[bytes] = []
    for entry in entries:
        match = pattern.match(entry)
        if match is None:
            return None
        out.append(bytes.fromhex(match.group(1)))
    return out


def _any_match(secrets: list[str], signed: bytes, received: list[bytes]) -> bool:
    matched = False
    for secret in secrets:
        expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).digest()
        for candidate in received:
            if hmac.compare_digest(expected, candidate):
                matched = True
    return matched


def verify_webhook(
    payload: str | bytes | bytearray,
    headers: Mapping[str, Any],
    secret: str | Iterable[str],
    tolerance_seconds: float | None = DEFAULT_TOLERANCE_SECONDS,
    *,
    now: datetime | float | int | None = None,
) -> WebhookEvent:
    """Verify a Finatic webhook delivery and return the validated event.

    ``payload`` must be the raw request body (``str`` or ``bytes``) exactly as
    received; a parsed dict cannot be re-serialized to the signed bytes.
    ``secret`` is one endpoint secret or an iterable of secrets (pass both the
    old and new secret during a rotation); any secret matching any signature
    entry authenticates the delivery.

    With the v2 headers present, ``tolerance_seconds`` bounds
    ``|now - Finatic-Signature-Timestamp|`` (the signed send time, never the
    body ``createdAt``); pass ``None`` or ``0`` to skip it. v1-only deliveries
    have no signed send time and are not window-checked. Deduplicate on
    ``eventId`` either way.

    Returns a ``WebhookEvent`` (an ``FDXWebhookPayload``). An ``eventType``
    newer than this SDK is accepted with ``is_known_event_type == False``.
    Raises ``WebhookVerificationError`` (with ``reason``) on any failure,
    including ``invalid_payload`` when the signed body does not match the
    generated model.

    @example
    ```python
    event = verify_webhook(request.body, request.headers, os.environ["FINATIC_WEBHOOK_SECRET"])
    print(event.event_type, event.event_id)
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
    secrets = [secret] if isinstance(secret, str) else list(secret)
    if not secrets or any(not isinstance(item, str) or not item for item in secrets):
        raise ValueError("verify_webhook needs the endpoint signing secret")

    v1_header = _header(headers, SIGNATURE_HEADERS)
    v2_header = _header(headers, SIGNATURE_V2_HEADERS)
    stamp_header = _header(headers, SIGNATURE_TIMESTAMP_HEADERS)
    if v1_header is None and v2_header is None and stamp_header is None:
        raise WebhookVerificationError(
            "missing_signature", "Finatic-Signature header is missing"
        )

    if v2_header is not None or stamp_header is not None:
        if v2_header is None or stamp_header is None:
            raise WebhookVerificationError(
                "invalid_signature_format",
                "Finatic-Signature-V2 and Finatic-Signature-Timestamp must be sent together",
            )
        if not _TIMESTAMP.match(stamp_header):
            raise WebhookVerificationError(
                "invalid_signature_format",
                "Finatic-Signature-Timestamp must be Unix seconds",
            )
        received = _parse_entries(v2_header, _V2_ENTRY)
        if received is None:
            raise WebhookVerificationError(
                "invalid_signature_format",
                "Finatic-Signature-V2 must be v2=<64 hex>[,v2=...]",
            )
        signed = stamp_header.encode("ascii") + b"." + body
        if not _any_match(secrets, signed, received):
            raise WebhookVerificationError(
                "signature_mismatch", "webhook signature does not match"
            )
        if tolerance_seconds:
            skew = abs(_now(now).timestamp() - int(stamp_header))
            if skew > float(tolerance_seconds):
                raise WebhookVerificationError(
                    "timestamp_outside_tolerance",
                    f"webhook send time is {skew:.0f}s from now "
                    f"(tolerance {tolerance_seconds}s)",
                )
    else:
        received = _parse_entries(v1_header or "", _V1_ENTRY)
        if received is None:
            raise WebhookVerificationError(
                "invalid_signature_format", "Finatic-Signature must be sha256=<hex>"
            )
        if not _any_match(secrets, body, received):
            raise WebhookVerificationError(
                "signature_mismatch", "webhook signature does not match"
            )

    try:
        event = decimal_json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise WebhookVerificationError(
            "invalid_payload", "webhook body is not valid JSON"
        ) from error
    if not isinstance(event, dict):
        raise WebhookVerificationError(
            "invalid_payload", "webhook body must be a JSON object"
        )
    return _validated_event(event)


__all__ = [
    "DEFAULT_TOLERANCE_SECONDS",
    "KNOWN_WEBHOOK_EVENT_TYPES",
    "WebhookEvent",
    "WebhookVerificationError",
    "verify_webhook",
]
